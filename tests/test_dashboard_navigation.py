"""Offline browser coverage for section navigation and compact charts."""
from .test_dashboard_pdf import _select_tab, _open_navigation, _show_metrics

import os
from dataclasses import replace
from pathlib import Path

import pytest
import pandas as pd
from playwright.sync_api import expect

from workflow_dashboard import dashboard_content as content
from workflow_dashboard.dashboard_html import render_dashboard
from .test_age_idle_action_matrix import _case, _analytics

# Reuse the existing opt-in Chrome/Edge setup and synthetic report generator.
from .browser_probes import install_browser_probes
from .test_dashboard_pdf import (
    _open,
    _open_raw,
    _settled,
)


def test_navigation_preserves_report_headings_and_components(cached_report_paths):
    markup = cached_report_paths["sample"].read_text(encoding="utf-8")
    for section in content.SECTION_CONTENT.values():
        assert f'>{section.title}</h2>' in markup
    for chart in content.CHART_CONTENT.values():
        title = chart.formatted(content.PresentationContext()).title
        assert f'<h2>{title}</h2>' in markup
    assert markup.count(' data-tab-panel="sections"') == 7
    assert markup.count(' data-tab-panel="operations"') == 2
    assert markup.count(' data-tab-panel="trends"') == 2
    assert markup.count(' data-tab-panel="staff"') == 0
    assert markup.count('class="plotly-graph-div') == 14
    assert markup.count('<dialog ') == 1
    for obsolete in ('Hide guide', 'legend-toggle', 'guide-ready', 'is-collapsed', 'setGuideExpanded'):
        assert obsolete not in markup
    assert "Up to 100" not in markup


@pytest.mark.parametrize('width', [3440, 2560, 1680, 1440, 1401, 1280, 1024, 720, 390])
@pytest.mark.parametrize('scenario', ['sample', 'empty', 'stress'])
def test_overview_metrics_are_readable_and_responsive(page, cached_report_paths, width, scenario):
    page.set_viewport_size({'width': width, 'height': 1000})
    _open(page, cached_report_paths[scenario])
    if width <= 900:
        assert page.locator('.kpi:visible').count() == 4
        _show_metrics(page)
        _open_navigation(page)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    expect(page.locator('.kpi-grid .kpi')).to_have_count(8)
    assert page.locator('.sidebar-label, .snapshot-context').count() == 0
    if width > 900:
        sidebar = page.locator('.dashboard-sidebar').bounding_box()
        assert sidebar['x'] == pytest.approx(0, abs=1)
        assert sidebar['width'] == 240
        assert page.locator('#overview-panel').bounding_box()['x'] == 272
    assert page.locator('.kpi-grid').evaluate(
        'grid => getComputedStyle(grid).gridTemplateColumns.split(" ").length'
    ) == (4 if width >= 1280 else 2)
    assert page.locator('.kpi').evaluate_all('''cards => cards.every(card =>
      card.scrollWidth <= card.clientWidth && card.querySelector('strong').getBoundingClientRect().height > 0)''')
    expect(page.locator('.dashboard-sidebar .authorship-credit')).to_have_text(
        'Developed by Sucharith Madhusoodana')
    expect(page.locator('.dashboard-header .authorship-credit')).to_be_hidden()
    assert page.locator('.overview-charts .js-plotly-plot').count() == 2
    assert page.locator('#plot-overview-backlog').count() == 0
    actions = page.locator('.overview-actions').bounding_box()
    charts = page.locator('.overview-charts').bounding_box()
    assert actions['width'] == pytest.approx(charts['width'], abs=1)
    page.wait_for_function('''() => [...document.querySelectorAll('.overview-charts .js-plotly-plot')]
      .every(plot => Math.abs(plot._fullLayout.width - plot.clientWidth) < 2)''')
    if os.environ.get('DASHBOARD_PDF_ARTIFACT_DIR') and (scenario == 'sample' or width in (1440, 390)):
        page.screenshot(path=str(Path(os.environ['DASHBOARD_PDF_ARTIFACT_DIR']) / f'dashy-{scenario}-{width}.png'), full_page=True)
    sidebar_link = page.locator('[data-tab-list="sections"] a').first
    assert sidebar_link.bounding_box()['height'] >= 36
    assert sidebar_link.evaluate('link => getComputedStyle(link).alignItems') == 'center'
    _select_tab(page, 'operations-panel')
    _settled(page)
    link = page.locator('[data-tab-list="operations"] a').first
    assert link.evaluate(
        'link => getComputedStyle(link).alignItems'
    ) == 'center'
    assert link.bounding_box()['height'] >= 36
    assert page.locator('.dashboard-tabs').evaluate(
        'shell => getComputedStyle(shell).marginTop'
    ) == '0px'
    artifact_dir = os.environ.get('DASHBOARD_PDF_ARTIFACT_DIR')
    if artifact_dir and scenario == 'sample':
        _select_tab(page, 'overview-panel')
        page.locator('.kpi-grid').screenshot(path=str(Path(artifact_dir) / f'overview-{width}.png'))
        _open_navigation(page)
        page.locator('[data-tab-list="sections"]').screenshot(path=str(Path(artifact_dir) / f'tabs-{width}.png'))


def test_compact_tabs_keep_large_touch_targets(browser, cached_report_paths):
    with browser.new_context(has_touch=True, is_mobile=True,
                             viewport={'width': 390, 'height': 700}, offline=True) as context:
        page = context.new_page()
        _open(page, cached_report_paths['sample'])
        _select_tab(page, 'operations-panel')
        _open_navigation(page)
        _settled(page)
        for group in ['sections', 'operations']:
            link = page.locator(f'[data-tab-list="{group}"] a').first
            assert link.bounding_box()['height'] >= 44


def test_navigation_keyboard_and_remembered_drilldown(page, cached_report_paths):
    _open(page, cached_report_paths["sample"])
    expect(page.locator('#overview-panel')).to_be_visible()
    expect(page.locator('#case-metrics-panel')).to_be_hidden()
    expect(page.locator('#trends-panel')).to_be_hidden()
    primary = page.get_by_role('tablist', name='Dashboard sections')
    expect(primary.get_by_role('tab')).to_have_count(7)
    expect(primary).to_have_attribute('aria-orientation', 'vertical')
    assert primary.get_by_role('tab').all_text_contents() == [
        'Dashboard Overview', 'Operational Workload', 'Risk Overview',
        'Evaluation Types', 'Trends', 'Submission Activity', 'Observations',
    ]
    primary.get_by_role('tab', name='Dashboard Overview', exact=True).focus()
    page.keyboard.press('ArrowDown')
    expect(page.locator('#tab-operations-panel')).to_be_focused()
    page.keyboard.press('End')
    expect(page.locator('#tab-exceptions-panel')).to_be_focused()
    expect(page.locator('#overview-panel')).to_be_visible()
    page.keyboard.press('Space')
    expect(page.locator('#exceptions-panel')).to_be_visible()
    page.keyboard.press('Home')
    page.keyboard.press('Enter')
    expect(page.locator('#overview-panel')).to_be_visible()
    _select_tab(page, 'operations-panel')
    expect(page.locator('#overview-panel')).to_be_hidden()
    expect(page.locator('#workflow-guide')).to_be_hidden()
    page.locator('#tab-case-metrics-panel').focus()
    page.keyboard.press('ArrowLeft')
    expect(page.locator('#tab-aging-panel')).to_be_focused()
    page.keyboard.press('Enter')
    expect(page.locator('#aging-panel')).to_be_visible()
    _select_tab(page, 'risk-panel')
    expect(page.locator('#risk-panel')).to_be_visible()
    page.locator('[data-action-bucket]:not([disabled])').first.click()
    selected = page.locator('#age-idle-action-rows').inner_text()
    assert selected
    _select_tab(page, 'staff-panel')
    expect(page.locator('#plot-submitted-by-workload')).to_be_visible()
    expect(page.locator('#plot-submitted-by-date-activity')).to_be_visible()
    _select_tab(page, 'trends-panel')
    _select_tab(page, 'trends-history-panel')
    expect(page.locator('#trends-history-panel')).to_be_visible()
    expect(page.locator('#trends-completions-panel')).to_be_hidden()
    _select_tab(page, 'risk-panel')
    expect(page.locator('#risk-panel')).to_be_visible()
    assert page.locator('#age-idle-action-rows').inner_text() == selected
    _select_tab(page, 'trends-panel')
    expect(page.locator('#trends-history-panel')).to_be_visible()
    expect(page.locator('#tab-trends-history-panel')).to_have_attribute('aria-selected', 'true')


def test_deep_links_history_and_view_list(page, cached_report_paths):
    path = cached_report_paths['sample']
    _open(page, path)
    _select_tab(page, 'risk-panel')
    _select_tab(page, 'trends-panel')
    _select_tab(page, 'trends-history-panel')
    page.go_back()
    expect(page.locator('#trends-completions-panel')).to_be_visible()
    page.go_back()
    expect(page.locator('#risk-panel')).to_be_visible()
    page.go_back()
    expect(page.locator('#overview-panel')).to_be_visible()
    page.go_forward()
    expect(page.locator('#risk-panel')).to_be_visible()
    page.goto(path.as_uri() + '#trends-history-panel')
    expect(page.locator('#trends-history-panel')).to_be_visible()
    page.reload()
    expect(page.locator('#trends-history-panel')).to_be_visible()
    _select_tab(page, 'overview-panel')
    trends_link = page.locator('#overview-panel a.overview-link[href="#trends-panel"]')
    expect(trends_link).to_have_text('Explore trends →')
    assert page.locator('#trends-panel a.overview-link').count() == 0
    trends_link.click()
    expect(page.locator('#trends-panel')).to_be_visible()
    assert page.evaluate('location.hash') == '#trends-panel'
    _select_tab(page, 'overview-panel')
    page.locator('.kpi-link').click()
    expect(page.locator('#exceptions-panel')).to_be_visible()
    expect(page.locator('#problem-rows-table')).to_be_focused()
    assert page.evaluate('location.hash') == '#problem-rows-table'


def test_age_bar_rounding_matches_kpi(page, tmp_path):
    cases = pd.DataFrame([_case("rounding", age_days=23.15, idle_days=1.25)])
    analytics = _analytics(cases.to_dict("records"))
    path = render_dashboard(df=cases, analytics=analytics, history=pd.DataFrame(),
                            owner_history=pd.DataFrame(), output_path=tmp_path / "rounding.html")
    _open(page, path)
    _select_tab(page, 'operations-panel')
    _select_tab(page, 'aging-panel')
    annotations = page.locator('#plot-aging-by-step .annotation-text').all_text_contents()
    assert '23.2 days' in annotations
    assert 'Overall median: 23.2 days' in annotations
    assert page.locator('#plot-aging-by-step').evaluate('p => p.layout.shapes[0].x0') == 23.15
    assert next(k.value for k in analytics.kpis if k.key == "typical_wait_time") == "23.2 days"


def test_drilldown_rounding_matches_chart_and_kpi(page, tmp_path):
    cases = pd.DataFrame([_case("rounding", age_days=2.55, idle_days=1.25)])
    analytics = _analytics(cases.to_dict("records"))
    path = render_dashboard(df=cases, analytics=analytics, history=pd.DataFrame(),
                            owner_history=pd.DataFrame(), output_path=tmp_path / "rounding.html")
    _open(page, path)
    assert next(k.value for k in analytics.kpis if k.key == "typical_wait_time") == "2.6 days"
    _select_tab(page, 'risk-panel')
    page.locator('[data-action-bucket="young_active"]').click()
    cells = page.locator('#age-idle-action-rows td')
    expect(cells.nth(3)).to_have_text("2.6 days")
    expect(cells.nth(4)).to_have_text("1.3 days")
    assert page.locator('#plot-age-idle-action-matrix').evaluate(
        'plot => plot.data[0].customdata[0][2]'
    ) == "2.6"


@pytest.mark.parametrize('width', [1440, 1280, 1024, 720, 390])
def test_compact_layout_and_plot_resize(page, cached_report_paths, width):
    page.set_viewport_size({'width': width, 'height': 900})
    _open(page, cached_report_paths['sample'])
    _select_tab(page, 'operations-panel')
    columns = 2 if width >= 1280 else 1
    assert page.locator('.case-metrics-grid').evaluate(
        'grid => getComputedStyle(grid).gridTemplateColumns.split(" ").length'
    ) == columns
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    _select_tab(page, 'aging-panel')
    expect(page.locator('#plot-workflow-aging-matrix')).to_be_visible()
    if width >= 1280:
        tops = page.locator('.aging-grid .chart-container').evaluate_all(
            'cards => cards.map(card => card.getBoundingClientRect().top)'
        )
        assert tops[1] > tops[0] + 380
    artifact_dir = os.environ.get('DASHBOARD_PDF_ARTIFACT_DIR')
    if artifact_dir:
        Path(artifact_dir).mkdir(parents=True, exist_ok=True)
        page.locator('#aging-panel').screenshot(path=str(Path(artifact_dir) / f'aging-{width}.png'))
    _select_tab(page, 'staff-panel')
    plot = page.locator('#plot-submitted-by-date-activity')
    expect(page.locator('#plot-submitted-by-workload')).to_be_visible()
    expect(plot).to_be_visible()
    page.wait_for_function("""() => {
      const plot = document.getElementById('plot-submitted-by-date-activity');
      return Math.abs(plot._fullLayout.width - plot.clientWidth) < 2;
    }""")
    assert plot.evaluate('plot => plot._fullLayout.height') >= 280
    _select_tab(page, 'operations-panel')
    _select_tab(page, 'case-metrics-panel')
    _settled(page)
    if width >= 1280:
        assert page.locator('.case-metrics-grid').bounding_box()['height'] > 500
    if artifact_dir:
        page.locator('#case-metrics-panel').screenshot(path=str(Path(artifact_dir) / f'metrics-{width}.png'))
    _select_tab(page, 'trends-panel')
    if width > 900:
        page.evaluate("window.scrollTo({top: document.querySelector('.dashboard-tabs').offsetTop + 150, behavior: 'instant'})")
        page.wait_for_function("() => Math.abs(document.querySelector('.dashboard-sidebar').getBoundingClientRect().top - 60) < 2")


def test_all_observations_scroll_and_print_without_changing_selection(page, cached_report_paths):
    _open(page, cached_report_paths['stress'])
    page.locator('.kpi-link').click()
    expect(page.locator('#problem-rows-table tbody tr')).to_have_count(120)
    expect(page.locator('#problem-rows-table .table-summary')).to_have_text('Showing 120 of 120 observations')
    _settled(page)
    scroll = page.locator('#problem-rows-table .table-scroll')
    assert scroll.bounding_box()['height'] <= 640
    assert scroll.evaluate('table => table.scrollHeight > table.clientHeight')
    scroll.evaluate('table => table.scrollTop = table.scrollHeight')
    assert scroll.evaluate('table => table.scrollTop > 0')
    page.emulate_media(media='print')
    assert page.locator('[data-tab-panel="sections"]:visible').count() == 7
    assert page.locator('[data-tab-panel="operations"]:visible').count() == 2
    assert page.locator('[data-tab-panel="trends"]:visible').count() == 2
    assert page.locator('#staff-panel .chart-container:visible').count() == 2
    expect(page.locator('.dashboard-tabbar').first).to_be_hidden()
    expect(page.locator('#age-idle-action-drilldown')).to_be_hidden()
    assert scroll.evaluate('table => table.clientHeight >= table.scrollHeight - 1')
    page.emulate_media(media='screen')
    expect(page.locator('#exceptions-panel')).to_be_visible()
    expect(page.locator('#operations-panel')).to_be_hidden()


def test_report_content_remains_readable_without_javascript(browser, cached_report_paths):
    path = cached_report_paths['sample']
    with browser.new_context(java_script_enabled=False, offline=True) as context:
        value = context.new_page()
        value.goto(path.as_uri())
        assert value.locator('[data-tab-panel="sections"]:visible').count() == 7
        expect(value.locator('.dashboard-tabbar').first).to_be_hidden()
        expect(value.locator('#problem-rows-table')).to_be_visible()
        expect(value.locator('#workflow-guide')).to_be_hidden()
        value.emulate_media(media='print')
        expect(value.locator('.legend-item:visible')).to_have_count(6)


def test_failed_enhancement_restores_the_readable_report(page, cached_report_paths):
    path = cached_report_paths['sample']
    page.add_init_script("""window.ResizeObserver = class {
      constructor() { window.navigationFailureReached = true; throw new Error('synthetic failure'); }
    };""")
    page.goto(path.as_uri())
    page.wait_for_function('() => window.navigationFailureReached === true')
    assert page.locator('[data-tab-panel="sections"]:visible').count() == 7
    expect(page.locator('.dashboard-tabbar').first).to_be_hidden()
    expect(page.locator('#operations-panel')).to_have_attribute('aria-labelledby', 'operations-title')
    page.locator('.kpi-link').click()
    assert page.locator('[data-tab-panel="sections"]:visible').count() == 7


def test_workload_bar_charts_and_status_kpis_display_shares_and_pills(page, cached_report_paths):
    _open(page, cached_report_paths['sample'])
    _select_tab(page, 'operations-panel')
    expect(page.locator('#plot-status-mix .status-kpi')).not_to_have_count(0)
    expect(page.locator('#plot-status-mix .status-bar-segment')).not_to_have_count(0)
    expect(page.locator('#plot-owner-workload .bartext').first).to_contain_text('%')
    expect(page.locator('#plot-in-the-works-by-step .bartext').first).to_contain_text('%')
    assert page.locator('#operations-panel .card-count-pill').count() == 5


@pytest.mark.parametrize('width', [1440, 1280, 1024, 720, 390])
def test_readable_chart_categories_and_risk_frame(page, cached_report_paths, width):
    page.set_viewport_size({'width': width, 'height': 900})
    _open(page, cached_report_paths['sample'])
    _select_tab(page, 'operations-panel')
    for panel, plot_id in [('case-metrics-panel', 'plot-in-the-works-by-step'),
                           ('aging-panel', 'plot-aging-by-step')]:
        _select_tab(page, panel)
        plot = page.locator('#' + plot_id)
        card = plot.locator('xpath=ancestor::div[contains(@class,"chart-container")][1]')
        assert plot.evaluate('p => p.data[0].type') == 'bar'
        card.locator('summary').click()
        assert card.locator('.chart-data-table tbody tr:visible').count() > 0
    _select_tab(page, 'risk-panel')
    _settled(page)
    risk = page.locator('#plot-age-idle-action-matrix')
    assert risk.evaluate('p => p._fullLayout.height') == 480
    assert risk.evaluate('p => p._fullLayout.showlegend') is False
    assert risk.evaluate('p => p.layout.annotations.length') == 3
    legend = page.locator('.action-matrix-card .chart-category-list')
    assert legend.bounding_box()['y'] >= risk.bounding_box()['y'] + risk.bounding_box()['height']
    button = legend.locator('button').first
    button.click()
    page.wait_for_function("() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === 'legendonly'")
    button.click()
    page.wait_for_function("() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === true")
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    artifact_dir = os.environ.get('DASHBOARD_PDF_ARTIFACT_DIR')
    if artifact_dir:
        page.wait_for_function("() => !document.querySelector('.dashboard-tabs').style.minHeight")
        page.mouse.move(0, 0)
        page.locator('.action-matrix-card').screenshot(
            path=str(Path(artifact_dir) / f'risk-{width}.png'),
            style='.dashboard-tabbar { position: static !important; }')


def test_footer_tracks_content_and_returns_to_top(page, cached_report_paths):
    _open(page, cached_report_paths['sample'])
    for panel in ['staff-panel', 'exceptions-panel', 'operations-panel']:
        _select_tab(page, panel)
        page.wait_for_function("() => !document.querySelector('.dashboard-tabs').style.minHeight")
        gap = page.evaluate("""() => document.querySelector('.page-footer').getBoundingClientRect().top
          - document.querySelector('[data-tab-panel="sections"]:not([hidden])').getBoundingClientRect().bottom""")
        assert gap == pytest.approx(24, abs=1)
        assert page.locator('.dashboard-tabs').evaluate("e => getComputedStyle(e).minHeight") == '0px'
    page.locator('.jump-to-top').click()
    page.wait_for_function('() => scrollY < 2')


@pytest.mark.parametrize("width", [1440, 1024, 720, 390])
def test_observation_headers_chips_and_contained_scroll(page, tmp_path, width):
    cases = pd.DataFrame([
        _case(str(i), age_days=30, idle_days=8, status=status,
              step_name=("Long workflow name pending additional documentation " * 3
                         if i % 2 else "W" * 180), item_label="X" * 180)
        for i, status in enumerate(["In Progress", "InProgress", "Needs Review",
                                    "NeedsReview", "Completed", "Unknown"])
    ])
    analytics = _analytics(cases.to_dict("records"))
    # Completed rows are still observations when supplied by the report's analytics.
    analytics = replace(analytics, exceptions=cases.assign(exception_reasons="Review these observations"))
    path = render_dashboard(df=cases, analytics=analytics, history=pd.DataFrame(),
                            owner_history=pd.DataFrame(), output_path=tmp_path / "observations.html")
    page.set_viewport_size({"width": width, "height": 900})
    _open(page, path)
    _select_tab(page, 'exceptions-panel')
    table = page.locator('#problem-rows-table table')
    assert table.locator('tbody tr').count() == 6
    assert table.locator('th').evaluate_all("""headers => headers.every(h => {
      const r = document.createRange(); r.selectNodeContents(h.querySelector('span') || h);
      return r.getClientRects().length === 1 && h.scrollWidth <= h.clientWidth;
    })""")
    expected_record_id = 108 if width <= 640 else 144
    assert table.locator('col').evaluate_all(
        'cols => cols.map(c => c.getBoundingClientRect().width)'
    ) == [expected_record_id, 240, 256, 112, 112, 248, 132, 164, 204, 204]
    assert table.locator('.observation-reason-tag').count() == 6
    assert table.locator('.observation-step').count() == 6
    assert table.locator('.observation-status').count() == 6
    assert table.locator('.observation-status-dot').count() == 0
    assert table.locator('.observation-status').evaluate_all("""badges => badges.every(b =>
      b.scrollWidth <= b.clientWidth && b.getBoundingClientRect().right <=
      b.closest('td').getBoundingClientRect().right &&
      getComputedStyle(b).fontSize === '12px' &&
      getComputedStyle(b).borderRadius === '6px')""")
    assert page.evaluate("""() => {
      const badge = document.querySelector('#problem-rows-table .observation-status.status-progress');
      const probe = document.createElement('span');
      probe.className = 'role-dot';
      probe.dataset.role = 'transcript';
      document.body.append(probe);
      const roleBg = getComputedStyle(probe).backgroundColor;
      const badgeStyle = getComputedStyle(badge);
      probe.remove();
      return badgeStyle.backgroundColor !== roleBg && badgeStyle.color !== roleBg;
    }""")
    assert table.locator('.observation-reason-tag').evaluate_all("""tags => tags.every(t =>
      t.scrollWidth <= t.clientWidth && t.getBoundingClientRect().right <=
      t.closest('td').getBoundingClientRect().right &&
      getComputedStyle(t).fontSize === '12px' &&
      getComputedStyle(t).borderRadius === '6px')""")
    assert table.locator('td').evaluate_all('cells => cells.every(c => c.scrollWidth <= c.clientWidth)')
    scroll = page.locator('#problem-rows-table .table-scroll')
    assert scroll.evaluate('s => s.scrollWidth > s.clientWidth')
    scroll.evaluate('s => s.scrollLeft = s.scrollWidth')
    assert scroll.evaluate('s => s.scrollLeft > 0')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    scroll.evaluate('s => s.scrollLeft = 0')
    artifact_dir = os.environ.get('DASHBOARD_PDF_ARTIFACT_DIR')
    if artifact_dir:
        page.locator('#problem-rows-table').screenshot(
            path=str(Path(artifact_dir) / f'observations-{width}.png'))
        scroll.evaluate('s => s.scrollLeft = 660')
        page.locator('#problem-rows-table').screenshot(
            path=str(Path(artifact_dir) / f'observations-workflow-{width}.png'))
        scroll.evaluate('s => s.scrollLeft = 980')
        page.locator('#problem-rows-table').screenshot(
            path=str(Path(artifact_dir) / f'observations-status-{width}.png'))
    page.emulate_media(media='print')
    page.set_viewport_size({'width': 980, 'height': 740})
    assert table.evaluate('t => t.scrollWidth <= t.clientWidth + 1')
    assert table.locator('th[data-field="status"], th[data-field="owner"]').evaluate_all(
        """headers => headers.every(h => {
          const r = document.createRange(); r.selectNodeContents(h.querySelector('span') || h);
          return r.getClientRects().length === 1 && h.scrollWidth <= h.clientWidth;
        })""")
    assert table.locator('.observation-step').evaluate_all('steps => steps.every(s => s.scrollWidth <= s.clientWidth)')

    assert table.locator('.observation-status.status-review').first.evaluate("""label => {
      return ['Needs', 'Review'].every(word => {
        const start = label.firstChild.textContent.indexOf(word);
        const r = document.createRange();
        r.setStart(label.firstChild, start); r.setEnd(label.firstChild, start + word.length);
        return r.getClientRects().length === 1;
      });
    }""")


def test_expanding_view_data_does_not_elongate_sibling_chart_card(page, cached_report_paths):
    page.set_viewport_size({"width": 1440, "height": 900})
    _open(page, cached_report_paths["sample"])
    left = page.locator(".overview-charts > .chart-container").nth(0)
    right = page.locator(".overview-charts > .chart-container").nth(1)
    left_rest = left.bounding_box()["height"]
    right_rest = right.bounding_box()["height"]
    assert abs(left_rest - right_rest) <= 2

    left.locator("summary").click()
    assert left.bounding_box()["height"] > left_rest + 80
    assert right.bounding_box()["height"] <= right_rest + 2
    assert not right.locator(".chart-data").evaluate("d => d.open")

    left.locator("summary").click()
    right.locator("summary").click()
    assert right.bounding_box()["height"] > right_rest + 80
    assert left.bounding_box()["height"] <= left_rest + 2
    assert not left.locator(".chart-data").evaluate("d => d.open")

    _select_tab(page, "trends-panel")
    _settled(page)
    trend_left = page.locator(".trend-completions-grid > .chart-container").nth(1)
    trend_right = page.locator(".trend-completions-grid > .chart-container").nth(2)
    trend_right_rest = trend_right.bounding_box()["height"]
    trend_left_rest = trend_left.bounding_box()["height"]
    trend_left.locator("summary").click()
    assert trend_left.bounding_box()["height"] > trend_left_rest + 60
    assert trend_right.bounding_box()["height"] <= trend_right_rest + 2


@pytest.mark.parametrize('scenario', ['sample', 'empty', 'stress'])
def test_report_structure_unique_ids_valid_links_and_plotly_order(cached_report_paths, scenario):
    from html.parser import HTMLParser

    class StructureParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids = []
            self.href_targets = []
            self.section_panels = []
            self.operations_panels = []
            self.trends_panels = []
            self.script_bodies = []
            self._in_script = False

        def handle_starttag(self, tag, attrs):
            attr_map = dict(attrs)
            if 'id' in attr_map:
                self.ids.append(attr_map['id'])
            if tag == 'a':
                href = attr_map.get('href', '')
                if href.startswith('#') and len(href) > 1:
                    self.href_targets.append(href[1:])
            panel_group = attr_map.get('data-tab-panel')
            if panel_group == 'sections':
                self.section_panels.append(attr_map.get('id'))
            elif panel_group == 'operations':
                self.operations_panels.append(attr_map.get('id'))
            elif panel_group == 'trends':
                self.trends_panels.append(attr_map.get('id'))
            if tag == 'script':
                self._in_script = True
                self.script_bodies.append('')

        def handle_data(self, data):
            if self._in_script:
                self.script_bodies[-1] += data

        def handle_endtag(self, tag):
            if tag == 'script':
                self._in_script = False

    markup = cached_report_paths[scenario].read_text(encoding='utf-8')
    parser = StructureParser()
    parser.feed(markup)

    # Every ID in the document must be unique and every internal anchor must resolve.
    assert len(parser.ids) == len(set(parser.ids))
    id_set = set(parser.ids)
    for target in parser.href_targets:
        assert target in id_set, f'Broken in-page anchor #{target} in {scenario}'

    # Exact section and subtab ordering.
    assert parser.section_panels == [
        'overview-panel',
        'operations-panel',
        'risk-panel',
        'evaluation-types-panel',
        'trends-panel',
        'staff-panel',
        'exceptions-panel',
    ]
    assert parser.operations_panels == ['case-metrics-panel', 'aging-panel']
    assert parser.trends_panels == ['trends-completions-panel', 'trends-history-panel']
    assert 'plot-status-mix' in id_set
    assert markup.count('class="kpi ') + markup.count('class="kpi"') == 8
    assert markup.count('class="legend-item"') == 6
    assert markup.count('class="plotly-graph-div') == 14

    # Bundled Plotly runtime appears exactly once, before any Plotly.newPlot chart initializer.
    import re
    bundle_indices = [
        idx for idx, body in enumerate(parser.script_bodies)
        if len(body) > 100_000 and 'plotly' in body.lower()
    ]
    plot_indices = [
        idx for idx, body in enumerate(parser.script_bodies)
        if re.search(r'Plotly\.newPlot\(\s*"plot-', body)
    ]
    assert len(bundle_indices) == 1
    assert len(plot_indices) == 14
    assert bundle_indices[0] < plot_indices[0]


def test_navigation_waits_for_delayed_chart_readiness(page, cached_report_paths):
    path = cached_report_paths['sample']
    page.add_init_script("""(() => {
      window._tabsReadyBeforeLastPlot = null;
      window._delayedReadyReleased = false;
      let _plotly;
      Object.defineProperty(window, 'Plotly', {
        configurable: true,
        get() { return _plotly; },
        set(val) {
          _plotly = val;
          if (val && typeof val.newPlot === 'function') {
            const orig = val.newPlot.bind(val);
            val.newPlot = function(id, ...rest) {
              const promise = orig(id, ...rest);
              if (id === 'plot-submitted-by-date-activity') {
                return promise.then(res => new Promise(resolve => {
                  setTimeout(() => {
                    window._tabsReadyBeforeLastPlot = document.body.classList.contains('tabs-ready');
                    window._delayedReadyReleased = true;
                    resolve(res);
                  }, 100);
                }));
              }
              return promise;
            };
          }
        },
      });
    })();""")
    page.goto(path.resolve().as_uri())
    page.wait_for_function("() => window._delayedReadyReleased === true")
    page.wait_for_function("() => document.body.classList.contains('tabs-ready')")
    assert page.evaluate("window._tabsReadyBeforeLastPlot") is False
    expect(page.locator('#overview-panel')).to_be_visible()
    expect(page.locator('#operations-panel')).to_be_hidden()
    _select_tab(page, 'trends-panel')
    expect(page.locator('#trends-panel')).to_be_visible()


def test_noscript_report_exposes_kpis_status_visual_disclosures_and_rows(browser, cached_report_paths):
    path = cached_report_paths['sample']
    with browser.new_context(java_script_enabled=False, offline=True) as context:
        value = context.new_page()
        value.goto(path.resolve().as_uri())
        assert value.locator('[data-tab-panel="sections"]:visible').count() == 7
        assert value.locator('.kpi-grid .kpi:visible').count() == 8
        expect(value.locator('#plot-status-mix')).to_be_visible()
        assert value.locator('[data-chart-data]').count() >= 10
        assert value.locator('#problem-rows-table tbody tr:visible').count() > 0


def test_category_toggle_supports_keyboard_pressed_state_and_trace_visibility(page, cached_report_paths):
    _open(page, cached_report_paths['sample'])
    _select_tab(page, 'risk-panel')
    button = page.locator('.action-matrix-card .chart-category-list button').first
    expect(button).to_have_attribute('aria-pressed', 'true')
    page.evaluate("""() => {
      window._categoryChangeEvents = [];
      document.addEventListener('dashboard-chart-data-change', e => {
        window._categoryChangeEvents.push(e.detail);
      });
    }""")

    button.focus()
    page.keyboard.press('Enter')
    expect(button).to_have_attribute('aria-pressed', 'false')
    page.wait_for_function(
        "() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === 'legendonly'"
    )
    assert page.evaluate("window._categoryChangeEvents") == ['plot-age-idle-action-matrix']

    page.keyboard.press('Space')
    expect(button).to_have_attribute('aria-pressed', 'true')
    page.wait_for_function(
        "() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === true"
    )
    assert page.evaluate("window._categoryChangeEvents") == [
        'plot-age-idle-action-matrix',
        'plot-age-idle-action-matrix',
    ]


def test_browser_probes_distinguish_delayed_creation_from_delayed_completion(page, cached_report_paths):
    path = cached_report_paths['sample']
    install_browser_probes(
        page,
        plotly_rules=[
            {'op': 'newPlot', 'plotId': 'plot-age-idle-action-matrix', 'mode': 'holdBefore'},
            {'op': 'newPlot', 'plotId': 'plot-submitted-by-workload', 'mode': 'holdAfter'},
        ],
    )
    _open_raw(page, path)
    page.wait_for_function(
        """() => window.__dashboardProbe.plotly.pending('newPlot').length === 2"""
    )

    state = page.evaluate(
        """() => {
          const beforeEl = document.getElementById('plot-age-idle-action-matrix');
          const afterEl = document.getElementById('plot-submitted-by-workload');
          return {
            beforeHasClass: beforeEl.classList.contains('js-plotly-plot'),
            beforeHasOn: typeof beforeEl.on === 'function',
            beforeReady: beforeEl.dataset.pdfReady || null,
            afterHasClass: afterEl.classList.contains('js-plotly-plot'),
            afterHasOn: typeof afterEl.on === 'function',
            afterReady: afterEl.dataset.pdfReady || null,
          };
        }"""
    )
    # Delayed creation has not invoked original newPlot yet; delayed completion has.
    assert state == {
        'beforeHasClass': False,
        'beforeHasOn': False,
        'beforeReady': None,
        'afterHasClass': True,
        'afterHasOn': True,
        'afterReady': None,
    }

    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('newPlot')") == 2
    page.wait_for_function(
        """() => ['plot-age-idle-action-matrix', 'plot-submitted-by-workload']
          .every(id => document.getElementById(id).dataset.pdfReady === 'true')"""
    )


@pytest.mark.parametrize('scenario', ['sample', 'empty'])
def test_expected_plotly_containers_match_figure_inventory_and_exclude_status_svg(page, cached_report_paths, scenario):
    from workflow_dashboard.charts.embed import FIGURE_ORDER, plot_div_id

    _open(page, cached_report_paths[scenario])
    expected_ids = [plot_div_id(key) for key in FIGURE_ORDER]
    container_ids = page.evaluate(
        "() => Array.from(document.querySelectorAll('.chart-container .plotly-graph-div'), el => el.id)"
    )
    assert len(container_ids) == len(expected_ids) == 14
    assert len(set(container_ids)) == len(container_ids)
    assert set(container_ids) == set(expected_ids)
    assert 'plot-status-mix' not in container_ids


@pytest.mark.parametrize('scenario', ['sample', 'empty'])
def test_delayed_creation_withholds_tabs_and_print_until_all_expected_plots_ready(page, cached_report_paths, scenario):
    path = cached_report_paths[scenario]
    install_browser_probes(
        page,
        plotly_rules=[
            {'op': 'newPlot', 'plotId': 'plot-age-idle-action-matrix', 'mode': 'holdBefore'},
            {'op': 'newPlot', 'plotId': 'plot-submitted-by-workload', 'mode': 'holdBefore'},
        ],
    )
    _open_raw(page, path)
    page.wait_for_function(
        """() => window.__dashboardProbe.plotly.pending('newPlot').length === 2 &&
          Array.from(document.querySelectorAll('.chart-container .plotly-graph-div'))
            .filter(el => el.dataset.pdfReady === 'true').length === 12"""
    )

    # At 12/14 ready: tabs must NOT be initialized yet.
    assert page.evaluate("() => document.body.classList.contains('tabs-ready')") is False

    # Triggering Save PDF early (even before tabs-ready reveals the sidebar) must wait instead of printing 12/14 charts.
    page.evaluate("() => document.getElementById('save-pdf').click()")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.evaluate("() => window.printCalls") == 0

    # Release first withheld plot (13/14 ready): tabs and print must STILL wait.
    assert page.evaluate(
        "() => window.__dashboardProbe.plotly.releaseMatching('newPlot', 'plot-age-idle-action-matrix')"
    ) == 1
    page.wait_for_function(
        "() => document.getElementById('plot-age-idle-action-matrix').dataset.pdfReady === 'true'"
    )
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.evaluate("() => document.body.classList.contains('tabs-ready')") is False
    assert page.evaluate("() => window.printCalls") == 0

    # Release second withheld plot (14/14 ready): tabs initialize and print completes with all 14 charts.
    assert page.evaluate(
        "() => window.__dashboardProbe.plotly.releaseMatching('newPlot', 'plot-submitted-by-workload')"
    ) == 1
    page.wait_for_function("() => document.body.classList.contains('tabs-ready')")
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator('.pdf-chart').count() == 14
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator('#save-pdf')).to_be_enabled()


def test_permanent_init_failure_preserves_fallback_report_and_blocks_incomplete_pdf(page, cached_report_paths):
    path = cached_report_paths['sample']
    install_browser_probes(
        page,
        clock=True,
        plotly_rules=[
            {'op': 'newPlot', 'plotId': 'plot-submitted-by-workload', 'mode': 'never'},
        ],
    )
    _open_raw(page, path)
    page.wait_for_function(
        """() => Array.from(document.querySelectorAll('.chart-container .plotly-graph-div'))
          .filter(el => el.dataset.pdfReady === 'true').length === 13"""
    )

    # Fallback report stays readable with all 7 sections visible and controls working.
    assert page.evaluate("() => document.body.classList.contains('tabs-ready')") is False
    assert page.locator('[data-tab-panel="sections"]:visible').count() == 7
    page.locator('[data-action-bucket]:not([disabled])').first.click()
    expect(page.locator('#age-idle-action-drilldown')).to_be_visible()
    page.locator('#staff-volume-inspect').select_option(index=1)
    expect(page.locator('#staff-volume-drilldown')).to_be_visible()

    # Save PDF must not export an incomplete report when the 14th chart never finishes.
    page.evaluate("() => document.getElementById('save-pdf').click()")
    page.wait_for_function("() => window.__dashboardProbe.clock.pendingTimers().length > 0")
    page.evaluate("() => window.__dashboardProbe.clock.advance(30000)")
    page.wait_for_function(
        "() => document.getElementById('pdf-export-status').classList.contains('is-error')"
    )
    assert page.evaluate("() => window.printCalls") == 0
    assert page.locator('.pdf-chart').count() == 0
    assert page.evaluate("() => !document.getElementById('save-pdf').disabled") is True


def test_staff_and_risk_controls_clicked_before_plot_init_defer_cleanly(page, cached_staff_report_path):
    # 1. Staff 2025 clicked while Staff heatmap initial newPlot is still held.
    staff_path = cached_staff_report_path
    install_browser_probes(
        page,
        plotly_rules=[
            {'op': 'newPlot', 'plotId': 'plot-submitted-by-date-activity', 'mode': 'holdBefore'},
        ],
    )
    _open_raw(page, staff_path)
    page.wait_for_function(
        """() => window.__dashboardProbe.plotly.pending('newPlot', 'plot-submitted-by-date-activity').length === 1 &&
          Array.from(document.querySelectorAll('.chart-container .plotly-graph-div'))
            .filter(el => el.dataset.pdfReady === 'true').length === 13"""
    )
    assert page.evaluate("() => document.body.classList.contains('tabs-ready')") is False

    # Click Staff 2025 before initialization completes: must NOT render prematurely or enable tabs.
    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    group.get_by_role('button', name='2025', exact=True).click()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.evaluate("() => document.body.classList.contains('tabs-ready')") is False
    assert page.evaluate(
        "() => document.getElementById('plot-submitted-by-date-activity').dataset.pdfReady || null"
    ) is None
    # Rest of fallback document remains usable while Staff plot initializes.
    page.locator('[data-action-bucket]:not([disabled])').first.click()
    expect(page.locator('#age-idle-action-drilldown')).to_be_visible()

    # Release initial newPlot: tabs initialize, queued 2025 period applies cleanly (no stale 2026 overwrite).
    assert page.evaluate(
        "() => window.__dashboardProbe.plotly.releaseMatching('newPlot', 'plot-submitted-by-date-activity')"
    ) == 1
    page.wait_for_function("() => document.body.classList.contains('tabs-ready')")
    page.wait_for_function(
        """() => {
          const p = document.getElementById('plot-submitted-by-date-activity');
          const g = document.querySelector('[aria-label="Period for Cases submitted by staff and date"]');
          return p && p.dataset.pdfReady === 'true' && p.dataset.confirmedPeriod === '2025' &&
            g && g.getAttribute('aria-busy') === null;
        }"""
    )
    _select_tab(page, 'staff-panel')
    expect(group.get_by_role('button', name='2025', exact=True)).to_have_attribute('aria-pressed', 'true')
    staff_state = page.evaluate(
        """() => {
          const p = document.getElementById('plot-submitted-by-date-activity');
          return {
            xLength: p.data[0].x.length,
            dates: p.data[0].customdata[0].map(c => c[1]),
            confirmedPeriod: p.dataset.confirmedPeriod,
            pdfReady: p.dataset.pdfReady,
          };
        }"""
    )
    assert staff_state['confirmedPeriod'] == '2025'
    assert staff_state['pdfReady'] == 'true'
    assert all('2025' in label for label in staff_state['dates'])

    page.locator('#save-pdf').click()
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator('.pdf-chart').count() == 14
    staff_capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity').pop()"
    )
    assert staff_capture['selectedPeriod'] == '2025'
    assert all('2025' in cell[1] for row in staff_capture['firstTraceCustomdata'] for cell in row)
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")

    # 2. Risk legend clicked while Risk matrix initial newPlot is still held.
    risk_page = page.context.new_page()
    try:
        install_browser_probes(
            risk_page,
            plotly_rules=[
                {'op': 'newPlot', 'plotId': 'plot-age-idle-action-matrix', 'mode': 'holdBefore'},
            ],
        )
        _open_raw(risk_page, staff_path)
        risk_page.wait_for_function(
            """() => window.__dashboardProbe.plotly.pending('newPlot', 'plot-age-idle-action-matrix').length === 1 &&
              Array.from(document.querySelectorAll('.chart-container .plotly-graph-div'))
                .filter(el => el.dataset.pdfReady === 'true').length === 13"""
        )
        assert risk_page.evaluate("() => document.body.classList.contains('tabs-ready')") is False

        risk_page.evaluate("() => { window.__origRiskEl = document.getElementById('plot-age-idle-action-matrix'); }")
        legend_btn = risk_page.locator('.action-matrix-card .chart-category-list button').first
        legend_btn.click()
        risk_page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

        # Must NOT replace uninitialized plot, set categoryError, or enable tabs prematurely.
        assert risk_page.evaluate("() => document.body.classList.contains('tabs-ready')") is False
        assert risk_page.evaluate(
            "() => document.getElementById('plot-age-idle-action-matrix') === window.__origRiskEl"
        ) is True
        assert risk_page.evaluate(
            "() => document.getElementById('plot-age-idle-action-matrix').dataset.categoryError || ''"
        ) == ''

        # Release initial newPlot: tabs initialize, queued legend hide applies, point click works, and print succeeds.
        assert risk_page.evaluate(
            "() => window.__dashboardProbe.plotly.releaseMatching('newPlot', 'plot-age-idle-action-matrix')"
        ) == 1
        risk_page.wait_for_function("() => document.body.classList.contains('tabs-ready')")
        risk_page.wait_for_function(
            """() => {
              const p = document.getElementById('plot-age-idle-action-matrix');
              return p && p.dataset.pdfReady === 'true' && !p.dataset.categoryError &&
                Array.isArray(p.data) && p.data[0].visible === 'legendonly';
            }"""
        )
        _select_tab(risk_page, 'risk-panel')
        expect(legend_btn).to_have_attribute('aria-pressed', 'false')

        # Verify Risk plotly_click binding works on the initialized chart.
        clicked_id = risk_page.evaluate(
            """() => {
              const p = document.getElementById('plot-age-idle-action-matrix');
              const pkgId = p.data[0].customdata[0][0];
              p.emit('plotly_click', { points: [{ customdata: [pkgId] }] });
              return pkgId;
            }"""
        )
        expect(risk_page.locator('#age-idle-action-drilldown-title')).to_have_text('Selected case')
        expect(risk_page.locator('#age-idle-action-rows')).to_contain_text(clicked_id)

        risk_page.locator('#save-pdf').click()
        risk_page.wait_for_function("() => window.printCalls === 1")
        assert risk_page.locator('.pdf-chart').count() == 14
        risk_capture = risk_page.evaluate(
            "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-age-idle-action-matrix').pop()"
        )
        assert risk_capture['visibleTraces'][0] == 'legendonly'
        assert risk_capture['fullVisibleTraces'][0] == 'legendonly'
        risk_page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    finally:
        risk_page.close()
