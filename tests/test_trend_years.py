"""Year filtering preserves metric semantics and offline chart behavior."""
from .test_dashboard_pdf import _select_tab

from dataclasses import replace
import os
from pathlib import Path

import pandas as pd
import pytest
from playwright.sync_api import expect

from workflow_dashboard.analytics import _closed_by_month, _daily_closures
from workflow_dashboard.charts.common import empty_figure as _empty_figure
from workflow_dashboard.charts.trends import (
    closed_by_month_trend as _closed_by_month_trend,
    daily_closures_chart as _daily_closures_chart,
    line_chart as _line_chart,
    recent_closures_chart as _recent_closures_chart,
    trend_views as _trend_views,
)
from workflow_dashboard.dashboard_components import (
    trend_controls as _trend_controls,
)
from workflow_dashboard.dashboard_html import render_dashboard
from .test_analytics_cohorts import build_sample_analytics, sample_cases
from .browser_probes import install_browser_probes
from .test_dashboard_pdf import _open, browser, page  # noqa: F401


AS_OF = pd.Timestamp('2027-01-06T16:00:00Z')


def _data():
    dates = pd.date_range('2026-12-20', '2027-01-05', freq='D', tz='UTC') + pd.Timedelta(hours=16)
    cases = pd.DataFrame({'last_activity_at': dates, 'submitted_at': dates - pd.Timedelta(days=5)})
    history = pd.DataFrame({
        'generated_at': dates, 'backlog_count': range(17),
        'median_age_days': [2.55] * 17,
    })
    return _daily_closures(cases, AS_OF), _closed_by_month(cases, AS_OF), history


def _report(path):
    daily, monthly, history = _data()
    analytics = build_sample_analytics()
    analytics = replace(analytics, generated_at=AS_OF, chart_tables={
        **analytics.chart_tables, 'daily_closures': daily, 'closed_by_month': monthly,
    })
    return render_dashboard(df=sample_cases(), analytics=analytics, history=history,
                            owner_history=pd.DataFrame(), output_path=path)


def test_year_views_keep_rolling_context_hover_and_month_labels():
    daily, monthly, history = _data()
    views = _trend_views(_daily_closures_chart(daily), 'daily_closures')
    assert list(views) == ['all', '2027', '2026']
    assert list(views['2027'].data[1].y) == [1.0] * 5
    assert list(views['2027'].data[1].customdata) == ['1.0'] * 5
    assert all(pd.Timestamp(x).year == 2027 for x in views['2027'].data[0].x)
    months = _trend_views(_closed_by_month_trend(monthly), 'closed_by_month')
    assert list(months['2027'].layout.xaxis.ticktext) == ['Jan 27 (MTD)']
    assert list(months['2027'].data[0].text) == ['5']
    assert monthly.closed_month_label.tolist() == ['Dec 2026', 'Jan 2027 (MTD)']
    assert '%Y' in months['2027'].data[0].hovertemplate
    age = _trend_views(_line_chart(history, 'median_age_days', 'Age', 'Days', one_decimal=True), 'age_trend')
    assert age['all'].layout.xaxis.tickformat == '%b %-d\n%Y'
    assert age['2027'].layout.xaxis.tickformat == '%b %-d'
    assert age['2027'].data[0].customdata[0][1] == '2.6'


def test_empty_single_year_and_single_point_views():
    empty = _trend_views(_empty_figure('Empty'), 'backlog_trend')
    assert list(empty) == ['all']
    assert empty['all'].layout.height == 300
    assert _trend_controls(empty, 'backlog_trend') == ''
    history = pd.DataFrame({'generated_at': ['2027-01-01T04:30:00Z'], 'backlog_count': [4]})
    views = _trend_views(_line_chart(history, 'backlog_count', 'Backlog', 'Cases'), 'backlog_trend')
    assert list(views) == ['all', '2026']  # Eastern December 31
    controls = _trend_controls(views, 'backlog_trend')
    assert '2026' in controls and '<button' not in controls
    assert list(views['2026'].layout.xaxis.tickvals) == [pd.Timestamp('2026-12-31')]
    assert len(views['2026'].layout.xaxis.range) == 2
    recent = _recent_closures_chart(_data()[0], AS_OF)
    assert recent.layout.xaxis.tickformat == '%b %-d'
    assert '%Y' in recent.data[0].hovertemplate


def test_insufficient_age_year_is_labeled_without_hiding_other_years():
    history = pd.DataFrame({'generated_at': ['2025-12-01T16:00:00Z', '2026-01-02T16:00:00Z'],
        'median_age_days': [2.5, None], 'age_valid_count': [10, 1], 'age_total_count': [10, 10]})
    figure = _line_chart(
        history,
        'median_age_days',
        'Age',
        'Days',
        coverage_columns=('age_valid_count', 'age_total_count'),
        reference_line=(7.0, 'Backlog threshold (7 days)'),
    )
    views = _trend_views(figure, 'age_trend')
    assert views['2026'].layout.annotations[0].text == 'Insufficient Data'
    assert not views['2026'].layout.shapes
    assert len(views['2025'].layout.shapes) == 1
    assert views['2025'].layout.annotations[0].text == 'Backlog threshold (7 days)'


def test_dense_history_declutters_markers_while_preserving_isolated_points():
    dates = pd.date_range('2026-01-01', periods=45, freq='D', tz='UTC') + pd.Timedelta(hours=16)
    values = [float(i % 10 + 1) for i in range(45)]
    values[20] = None
    values[22] = None
    history = pd.DataFrame({'generated_at': dates, 'median_age_days': values})
    figure = _line_chart(history, 'median_age_days', 'Age', 'Days', one_decimal=True)
    sizes = list(figure.data[0].marker.size)
    assert sizes[21] > 0
    assert sizes[10] == 0


def test_monthly_mtd_bar_uses_distinct_fill_and_border_across_year_slices():
    _, monthly, _ = _data()
    views = _trend_views(_closed_by_month_trend(monthly), 'closed_by_month')
    assert views['2027'].data[0].marker.line.width == (1.5,)
    assert views['2026'].data[0].marker.line.width == (0.0,)
    assert views['2027'].data[0].marker.color[0] != views['2026'].data[0].marker.color[0]


@pytest.mark.parametrize('width', [1440, 1051, 1050, 390])
def test_independent_year_controls_uniform_layout_and_dates(page, tmp_path, width):
    page.set_viewport_size({'width': width, 'height': 1000})
    _open(page, _report(tmp_path / 'years.html'))
    _select_tab(page, 'trends-panel')
    page.wait_for_function('''() => {
      const plots = [...document.querySelectorAll('#trends-completions-panel .js-plotly-plot')];
      return !document.querySelector('.dashboard-tabs').style.minHeight &&
        plots.every(p => Math.abs(p._fullLayout.width - p.clientWidth) < 2);
    }''')
    comp_plots = page.locator('#trends-completions-panel .js-plotly-plot')
    assert comp_plots.count() == 3
    assert comp_plots.evaluate_all('''plots => plots.every(p =>
      p._fullLayout.height === (p.id === 'plot-daily-closures' ? 340 : 320))''')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert page.locator('#trends-completions-panel [data-trend-year][aria-pressed="true"]').all_text_contents() == ['2027'] * 2
    monthly_card = page.locator('#plot-closed-by-month').locator('xpath=ancestor::div[contains(@class,"chart-container")]')
    expect(monthly_card.locator('[data-trend-mtd-legend]')).to_be_visible()
    expect(monthly_card.locator('[data-trend-summary]')).to_contain_text('5 completed across 1 month')
    monthly_group = page.locator('[aria-label="Year for Cases completed by month"]')
    monthly_group.get_by_role('button', name='2026', exact=True).click()
    expect(monthly_card.locator('[data-trend-mtd-legend]')).to_be_hidden()
    expect(monthly_card.locator('[data-trend-summary]')).to_contain_text('12 completed across 1 month')
    assert not any('2027' in label or '2026' in label for label in page.locator('#plot-recent-closures .xtick').all_text_contents())

    _select_tab(page, 'trends-history-panel')
    page.wait_for_function('''() => {
      const plots = [...document.querySelectorAll('#trends-history-panel .js-plotly-plot')];
      return !document.querySelector('.dashboard-tabs').style.minHeight &&
        plots.every(p => Math.abs(p._fullLayout.width - p.clientWidth) < 2);
    }''')
    history_plots = page.locator('#trends-history-panel .js-plotly-plot')
    assert history_plots.count() == 2
    assert history_plots.evaluate_all('plots => plots.every(p => p._fullLayout.height === 300)')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    artifact_dir = os.environ.get('DASHBOARD_PDF_ARTIFACT_DIR')
    if artifact_dir:
        Path(artifact_dir).mkdir(parents=True, exist_ok=True)
        page.locator('#trends-panel').screenshot(path=str(Path(artifact_dir) / f'years-{width}.png'))
    assert page.locator('#trends-history-panel [data-trend-year][aria-pressed="true"]').all_text_contents() == ['2027'] * 2
    group = page.locator('[aria-label="Year for Backlog trend — open cases over 7 days"]')
    backlog_summary = page.locator('[data-trend-summary="plot-backlog-trend"]')
    expect(backlog_summary).to_contain_text('5 saved days')
    group.get_by_role('button', name='All years', exact=True).focus()
    page.keyboard.press('Enter')
    expect(group.get_by_role('button', name='All years', exact=True)).to_have_attribute('aria-pressed', 'true')
    expect(backlog_summary).to_contain_text('17 saved days')
    assert page.locator('#plot-backlog-trend').evaluate('p => p.data[0].x.length') == 17
    labels = page.locator('#plot-backlog-trend .xtick').all_text_contents()
    assert sum('2026' in label for label in labels) == 1
    assert sum('2027' in label for label in labels) == 1
    assert page.locator('#plot-age-trend').evaluate('p => p.data[0].x.length') == 5
    group.get_by_role('button', name='2026', exact=True).click()
    expect(group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')
    expect(backlog_summary).to_contain_text('12 saved days')
    assert all('2026' not in label for label in page.locator('#plot-backlog-trend .xtick').all_text_contents())
    _select_tab(page, 'operations-panel')
    disabled = page.locator('.action-group-button:disabled')
    assert disabled.count() > 0
    assert disabled.evaluate_all('buttons => buttons.every(b => getComputedStyle(b).borderTopColor === getComputedStyle(b).borderRightColor)')
    _select_tab(page, 'trends-panel')
    expect(group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')


def test_pdf_preserves_period_and_waits_for_year_update(page, tmp_path):
    _open(page, _report(tmp_path / 'years.html'))
    _select_tab(page, 'trends-panel')
    group = page.locator('[aria-label="Year for Cases completed by month"]')
    page.evaluate('''() => {
      const react = Plotly.react;
      Plotly.react = async (...args) => {
        await new Promise(resolve => { window.releaseYearUpdate = resolve; });
        Plotly.react = react;
        return react(...args);
      };
    }''')
    group.get_by_role('button', name='2026', exact=True).click()
    page.locator('#save-pdf').click()
    assert page.evaluate('window.printCalls') == 0
    assert page.locator('.pdf-chart').count() == 0
    page.evaluate('window.releaseYearUpdate()')
    page.wait_for_function('() => window.printCalls === 1')
    expect(group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')
    page.emulate_media(media='print')
    expect(group.get_by_role('button', name='2026', exact=True)).to_be_visible()
    expect(group.get_by_role('button', name='2027', exact=True)).to_be_hidden()
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    page.emulate_media(media='screen')
    expect(group.get_by_role('button', name='2027', exact=True)).to_be_visible()
    assert page.locator('#plot-closed-by-month').evaluate('p => p.layout.xaxis.ticktext') == ['Dec 26']


@pytest.mark.parametrize('fail_export', [False, True])
def test_export_locks_year_controls_until_print_finishes_or_fails(page, tmp_path, fail_export):
    _open(page, _report(tmp_path / 'export-years.html'))
    _select_tab(page, 'trends-panel')
    page.evaluate('''fail => {
      const toImage = Plotly.toImage;
      Plotly.toImage = async (plot, ...args) => {
        const image = await toImage(plot, ...args);
        if (plot.id === 'plot-closed-by-month') {
          window.capturedMonthYears = plot.data[0].x.map(x => String(x).slice(0, 4));
          await new Promise(resolve => { window.releaseMonthlyImage = resolve; });
          if (fail) throw new Error('Synthetic image failure');
        }
        return image;
      };
    }''', fail_export)
    page.locator('#save-pdf').click()
    page.wait_for_function("() => typeof window.releaseMonthlyImage === 'function'")
    group = page.locator('[aria-label="Year for Cases completed by month"]')
    year = group.get_by_role('button', name='2026', exact=True)
    expect(year).to_be_disabled()
    expect(page.locator('[data-trend-year]:enabled')).to_have_count(0)
    year.evaluate('button => button.click()')
    expect(group.get_by_role('button', name='2027', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert page.evaluate('window.capturedMonthYears') == ['2027']
    page.evaluate('window.releaseMonthlyImage()')
    if fail_export:
        expect(page.locator('#pdf-export-status')).to_have_class('pdf-export-status is-error')
        assert page.evaluate('window.printCalls') == 0
    else:
        page.wait_for_function('() => window.printCalls === 1')
        expect(year).to_be_disabled()
        page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(year).to_be_enabled()
    expect(page.locator('[data-trend-year]:disabled')).to_have_count(0)
    year.click()
    expect(year).to_have_attribute('aria-pressed', 'true')
    assert page.locator('#plot-closed-by-month').evaluate('plot => plot.layout.xaxis.ticktext') == ['Dec 26']


@pytest.mark.parametrize('width', [1440, 390])
def test_monthly_labels_clear_the_title_and_fit_after_year_changes(page, tmp_path, width):
    stamp = pd.Timestamp('2026-12-16T16:00:00Z')
    dates = pd.date_range('2025-01-01', '2026-12-01', freq='MS', tz='UTC') + pd.Timedelta(hours=16)
    cases = pd.DataFrame({'last_activity_at': dates, 'submitted_at': dates - pd.Timedelta(days=1)})
    analytics = build_sample_analytics()
    analytics = replace(analytics, generated_at=stamp, chart_tables={
        **analytics.chart_tables, 'closed_by_month': _closed_by_month(cases, stamp),
    })
    path = render_dashboard(df=sample_cases(), analytics=analytics, history=pd.DataFrame(),
                            owner_history=pd.DataFrame(), output_path=tmp_path / 'monthly-labels.html')
    page.set_viewport_size({'width': width, 'height': 1000})
    _open(page, path)
    _select_tab(page, 'trends-panel')
    group = page.locator('[aria-label="Year for Cases completed by month"]')
    plot = page.locator('#plot-closed-by-month')
    for year in ('2026', '2025', 'All years'):
        group.get_by_role('button', name=year, exact=True).click()
        expect(group.get_by_role('button', name=year, exact=True)).to_have_attribute('aria-pressed', 'true')
        page.wait_for_function("() => !document.querySelector('.dashboard-tabs').style.minHeight")
        errors = plot.evaluate('''plot => {
          const title = plot.querySelector('.xtitle').getBoundingClientRect();
          const bounds = plot.getBoundingClientRect();
          const errors = [];
          if (title.bottom > bounds.bottom + 1) errors.push('Axis title clipped');
          for (const tick of plot.querySelectorAll('.xtick text')) {
            const rect = tick.getBoundingClientRect();
            if (!rect.width || !rect.height) continue;
            if (rect.left < title.right && rect.right > title.left && rect.top < title.bottom && rect.bottom > title.top)
              errors.push(tick.textContent + ': overlaps title');
            if (rect.bottom > bounds.bottom + 1 || rect.left < bounds.left - 1 || rect.right > bounds.right + 1)
              errors.push(tick.textContent + ': clipped');
          }
          return errors;
        }''')
        assert not errors, (year, errors)
    artifact_dir = os.environ.get('DASHBOARD_PDF_ARTIFACT_DIR')
    if artifact_dir:
        plot.screenshot(path=str(Path(artifact_dir) / f'monthly-labels-{width}.png'))


def test_browser_probes_isolate_react_and_resize_overrides(page, tmp_path):
    install_browser_probes(page)
    _open(page, _report(tmp_path / 'probe-trends.html'))
    _select_tab(page, 'trends-panel')

    # Manual release on Plotly.react
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('react', 'plot-closed-by-month', { mode: 'holdBefore' })"
    )
    group = page.locator('[aria-label="Year for Cases completed by month"]')
    group.get_by_role('button', name='2026', exact=True).click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('react', 'plot-closed-by-month').length === 1"
    )
    assert group.get_by_role('button', name='2027', exact=True).get_attribute('aria-pressed') == 'true'
    page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('react', 'plot-closed-by-month')")
    expect(group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')

    # Rejection and synchronous throw modes are isolated to single calls.
    result = page.evaluate(
        """async () => {
          const plot = document.getElementById('plot-closed-by-month');
          window.__dashboardProbe.plotly.setRule('resize', 'plot-closed-by-month', { mode: 'reject', message: 'resize boom' });
          let resizeErr = null;
          try { await Plotly.Plots.resize(plot); } catch (e) { resizeErr = e.message; }

          window.__dashboardProbe.plotly.setRule('react', 'plot-closed-by-month', { mode: 'throwSync', message: 'sync boom' });
          let syncErr = null;
          try { Plotly.react(plot, plot.data, plot.layout, plot._context); } catch (e) { syncErr = e.message; }

          // Next call passes cleanly without lingering override.
          await Plotly.Plots.resize(plot);
          return { resizeErr, syncErr };
        }"""
    )
    assert result == {'resizeErr': 'resize boom', 'syncErr': 'sync boom'}


def test_trend_sync_throw_and_monthly_legend_recovery(page, tmp_path):
    install_browser_probes(page)
    _open(page, _report(tmp_path / 'trend-recovery.html'))
    _select_tab(page, 'trends-panel')

    monthly_card = page.locator('#plot-closed-by-month').locator('xpath=ancestor::div[contains(@class,"chart-container")]')
    monthly_group = page.locator('[aria-label="Year for Cases completed by month"]')
    daily_group = page.locator('[aria-label="Year for Daily completed cases"]')

    # Synchronous throw during Plotly.react clears aria-busy, preserves 2027 + MTD legend, and leaves neighbors untouched.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('react', 'plot-closed-by-month', { mode: 'throwSync', message: 'sync throw' })"
    )
    monthly_group.get_by_role('button', name='2026', exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('[aria-label=\"Year for Cases completed by month\"]').getAttribute('aria-busy') === null"
    )
    expect(monthly_group.get_by_role('button', name='2027', exact=True)).to_have_attribute('aria-pressed', 'true')
    expect(monthly_card.locator('[data-trend-mtd-legend]')).to_be_visible()
    expect(monthly_card.locator('[data-trend-summary]')).to_contain_text('5 completed across 1 month')
    assert monthly_group.locator('[role="status"]').inner_text().strip() != ''
    assert page.locator('#plot-closed-by-month').evaluate('p => p.dataset.pdfReady') == 'true'

    # Neighbor chart remains completely independent and interactive.
    daily_group.get_by_role('button', name='2026', exact=True).click()
    expect(daily_group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')

    # Retry succeeds and hides MTD legend for 2026, then All years restores MTD legend.
    monthly_group.get_by_role('button', name='2026', exact=True).click()
    expect(monthly_group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')
    expect(monthly_card.locator('[data-trend-mtd-legend]')).to_be_hidden()
    expect(monthly_card.locator('[data-trend-summary]')).to_contain_text('12 completed across 1 month')
    assert monthly_group.locator('[role="status"]').inner_text().strip() == ''

    monthly_group.get_by_role('button', name='All years', exact=True).click()
    expect(monthly_group.get_by_role('button', name='All years', exact=True)).to_have_attribute('aria-pressed', 'true')
    expect(monthly_card.locator('[data-trend-mtd-legend]')).to_be_visible()


def test_hung_chart_update_retires_rebuilds_element_and_ignores_late_completion(page, tmp_path):
    install_browser_probes(page, clock=True)
    _open(page, _report(tmp_path / 'hung-update.html'))
    _select_tab(page, 'trends-panel')

    monthly_group = page.locator('[aria-label="Year for Cases completed by month"]')
    # Hold Plotly.react indefinitely before calling original (simulates a stalled update).
    page.evaluate(
        """() => {
          window.__originalMonthlyEl = document.getElementById('plot-closed-by-month');
          window.__dashboardProbe.plotly.setRule('react', 'plot-closed-by-month', { mode: 'holdBefore' });
        }"""
    )
    monthly_group.get_by_role('button', name='2026', exact=True).click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('react', 'plot-closed-by-month').length === 1"
    )
    assert monthly_group.get_attribute('aria-busy') == 'true'

    # Advance past the chart update deadline (15s): attempt must retire, isolate old node, rebuild 2027, and unlock UI.
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        """() => document.querySelector('[aria-label="Year for Cases completed by month"]').getAttribute('aria-busy') === null &&
          document.getElementById('plot-closed-by-month').dataset.pdfReady === 'true'"""
    )
    isolated = page.evaluate(
        """() => {
          const live = document.getElementById('plot-closed-by-month');
          return {
            replaced: live !== window.__originalMonthlyEl,
            oldDetached: !window.__originalMonthlyEl.isConnected,
            oldId: window.__originalMonthlyEl.id,
            liveTicks: live.layout.xaxis.ticktext,
          };
        }"""
    )
    assert isolated == {
        'replaced': True,
        'oldDetached': True,
        'oldId': '',
        'liveTicks': ['Jan 27 (MTD)'],
    }
    expect(monthly_group.get_by_role('button', name='2027', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert monthly_group.locator('[role="status"]').inner_text().strip() != ''

    # Retry succeeds (switches to All years) and print must NOT be blocked by the abandoned promise.
    monthly_group.get_by_role('button', name='All years', exact=True).click()
    expect(monthly_group.get_by_role('button', name='All years', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert page.locator('#plot-closed-by-month').evaluate('p => p.data[0].x.length') == 2

    # Releasing the old abandoned call after retry MUST NOT overwrite live plot, button, status, or readiness.
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('react', 'plot-closed-by-month')") == 1
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    expect(monthly_group.get_by_role('button', name='All years', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert page.locator('#plot-closed-by-month').evaluate('p => p.data[0].x.length') == 2
    assert page.locator('#plot-closed-by-month').evaluate('p => p.dataset.pdfReady') == 'true'
    assert monthly_group.locator('[role="status"]').inner_text().strip() == ''

    # Save PDF succeeds immediately without waiting on the abandoned promise.
    page.locator('#save-pdf').click()
    page.wait_for_function("() => window.printCalls === 1")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator('#save-pdf')).to_be_enabled()


def test_timed_out_recovery_rebuild_isolates_node_and_allows_clean_retry(page, tmp_path):
    install_browser_probes(page, clock=True)
    _open(page, _report(tmp_path / 'hung-recovery.html'))
    _select_tab(page, 'trends-panel')

    monthly_group = page.locator('[aria-label="Year for Cases completed by month"]')
    # Hold BOTH the primary react AND the recovery newPlot past their 15s deadlines.
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.setRule('react', 'plot-closed-by-month', { mode: 'holdBefore' });
          window.__dashboardProbe.plotly.setRule('newPlot', 'plot-closed-by-month', { mode: 'holdBefore' });
        }"""
    )
    monthly_group.get_by_role('button', name='2026', exact=True).click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('react', 'plot-closed-by-month').length === 1"
    )
    # First timeout retires primary react and launches recovery newPlot (which also hangs).
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('newPlot', 'plot-closed-by-month').length === 1"
    )
    # Second timeout must isolate the hung recovery node too and unlock controls in error state.
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        """() => document.querySelector('[aria-label="Year for Cases completed by month"]').getAttribute('aria-busy') === null &&
          document.getElementById('plot-closed-by-month').dataset.periodError === 'true'"""
    )

    # Retry succeeds on the clean replacement target (switches to 2026).
    monthly_group.get_by_role('button', name='2026', exact=True).click()
    expect(monthly_group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')
    page.wait_for_function(
        "() => document.getElementById('plot-closed-by-month').dataset.pdfReady === 'true'"
    )

    # Releasing BOTH abandoned calls (old react + old recovery newPlot) must NOT overwrite 2026.
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('react', 'plot-closed-by-month')") == 1
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('newPlot', 'plot-closed-by-month')") == 1
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.evaluate("() => document.getElementById('plot-closed-by-month').layout.xaxis.ticktext") == ['Dec 26']
    assert page.evaluate("() => document.getElementById('plot-closed-by-month').dataset.pdfReady") == 'true'

    page.locator('#save-pdf').click()
    page.wait_for_function("() => window.printCalls === 1")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")


def test_repeated_timed_out_chart_rebuilds_release_detached_plots_and_resize_listeners(page, tmp_path):
    install_browser_probes(page, clock=True, track_resize_listeners=True)
    _open(page, _report(tmp_path / 'listener-cleanup.html'))
    _select_tab(page, 'trends-panel')

    baseline = page.evaluate("() => window.__dashboardProbe.resizeListeners.count()")
    assert baseline > 0

    monthly_group = page.locator('[aria-label="Year for Cases completed by month"]')
    for _ in range(3):
        page.evaluate(
            "() => window.__dashboardProbe.plotly.setRule('react', 'plot-closed-by-month', { mode: 'holdBefore' })"
        )
        monthly_group.get_by_role('button', name='2026', exact=True).click()
        page.wait_for_function(
            "() => window.__dashboardProbe.plotly.pending('react', 'plot-closed-by-month').length >= 1"
        )
        page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
        page.wait_for_function(
            """() => document.querySelector('[aria-label="Year for Cases completed by month"]').getAttribute('aria-busy') === null &&
              document.getElementById('plot-closed-by-month').dataset.pdfReady === 'true'"""
        )
        assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline

    # Releasing all 3 abandoned operations + resizing window must keep listener count at baseline.
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('react', 'plot-closed-by-month')") == 3
    page.evaluate(
        """() => new Promise(resolve => {
          window.dispatchEvent(new Event('resize'));
          requestAnimationFrame(() => requestAnimationFrame(resolve));
        })"""
    )
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline

    # Live chart still responds to clicks and prints cleanly.
    monthly_group.get_by_role('button', name='2026', exact=True).click()
    expect(monthly_group.get_by_role('button', name='2026', exact=True)).to_have_attribute('aria-pressed', 'true')
    page.locator('#save-pdf').click()
    page.wait_for_function("() => window.printCalls === 1")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline
