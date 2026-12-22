"""Data alternatives and keyboard visibility for offline reports."""
from .test_dashboard_pdf import _select_tab
from workflow_dashboard import theme
from .test_dashboard_pdf import _open, _report, browser, page  # noqa: F401


def test_help_keyboard_focus_uses_opaque_ring(page, tmp_path):
    _open(page, _report(tmp_path / 'focus.html'))
    for _ in range(20):
        page.keyboard.press('Tab')
        if page.locator('.info-button:focus-visible').count():
            break
    focused = page.locator('.info-button:focus-visible')
    assert focused.count() == 1
    assert focused.evaluate("e => getComputedStyle(e).outlineStyle") == 'solid'
    rgb = ', '.join(str(int(theme.value('focus-ring')[i:i + 2], 16)) for i in (1, 3, 5))
    assert focused.evaluate("e => getComputedStyle(e).outlineColor") == f'rgb({rgb})'


def test_default_focus_ring_has_sufficient_contrast():
    def luminance(color):
        rgb = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
                   for w, v in zip((.2126, .7152, .0722), rgb))
    ring = theme.value('focus-ring')
    assert ring.startswith('#') and len(ring) == 7
    for background in ('surface', 'primary-soft', 'surface-muted'):
        light, dark = sorted((luminance(ring), luminance(theme.value(background))), reverse=True)
        assert (light + .05) / (dark + .05) >= 3


def test_data_disclosure_preserves_values_and_escapes_labels():
    from workflow_dashboard.dashboard_data import data_disclosure
    markup = data_disclosure('demo', 'Demo', ['Step', 'Count'],
                             [(['<script>unsafe</script>', '0'], '', '<script>unsafe</script>')])
    assert '<caption>Demo</caption>' in markup
    assert '<th scope="col">Count</th>' in markup
    assert '&lt;script&gt;unsafe&lt;/script&gt;' in markup
    assert '<script>unsafe</script>' not in markup
    assert '>0</td>' in markup


def test_categorical_data_matches_the_chart(page, tmp_path):
    _open(page, _report(tmp_path / 'data.html', 'stress'))
    disclosure = page.locator('[data-chart-data="plot-overview-steps"]')
    disclosure.locator('summary').click()
    assert disclosure.locator('tbody tr:visible').count() == 1
    assert disclosure.locator('tbody td').last.inner_text() == '120'


def test_trend_data_tracks_year_selection(page, tmp_path):
    from .test_trend_years import _report as trend_report
    _open(page, trend_report(tmp_path / 'years.html'))
    _select_tab(page, 'trends-panel')
    disclosure = page.locator('[data-chart-data="plot-daily-closures"]')
    disclosure.locator('summary').click()
    assert disclosure.locator('tbody tr:visible').count() == 5
    controls = page.locator('#plot-daily-closures').locator('xpath=ancestor::div[contains(@class,"chart-container")]').locator('[data-trend-year]')
    controls.filter(has_text='2026').click()
    page.wait_for_function("document.querySelector('[data-chart-data=plot-daily-closures] tbody tr:not([hidden]) td').textContent.startsWith('2026')")
    assert disclosure.locator('tbody tr:visible').count() == 12
    assert '1.0' in disclosure.inner_text()


def test_heatmap_alternatives_include_counts_and_exclusions(tmp_path):
    markup = _report(tmp_path / 'matrices.html', 'stress').read_text(encoding='utf-8')
    assert 'data-chart-data="plot-workflow-aging-matrix"' in markup
    assert '<th scope="col">Excluded age</th>' in markup
    assert 'data-chart-data="plot-submitted-by-date-activity"' in markup
    assert 'data-chart-data="plot-submitted-by-workload"' in markup
    assert '<th scope="col">Completed</th>' in markup


def test_owner_workload_disclosure_matches_chart_order_with_missing_last(page, tmp_path):
    import pandas as pd
    from workflow_dashboard.analytics import build_analytics
    from workflow_dashboard.config import DashboardConfig
    from workflow_dashboard.dashboard_content import MISSING_SUBMITTER
    from workflow_dashboard.dashboard_html import render_dashboard
    from .test_analytics_cohorts import GENERATED_AT

    cases = pd.DataFrame(
        [
            {
                'record_id': f'case-{idx}',
                'item_label': f'No-Rule Transcript Evaluation | S{idx} | U',
                'step_name': 'Transcript Evaluator',
                'status': 'InProgress',
                'is_terminal': False,
                'owner': owner,
                'submitted_at': GENERATED_AT - pd.Timedelta(days=10),
                'last_activity_at': GENERATED_AT - pd.Timedelta(days=2),
                'age_days': 10.0,
                'idle_days': 2.0,
            }
            for idx, owner in enumerate([None, '', '   ', 'Alex Smith', 'Alex Smith', 'Morgan Lee'])
        ]
    )
    analytics = build_analytics(cases, config=DashboardConfig(), generated_at=GENERATED_AT)
    path = render_dashboard(
        df=cases,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / 'owner-disclosure.html',
    )
    _open(page, path)
    _select_tab(page, 'operations-panel')
    chart_order = page.locator('#plot-owner-workload').evaluate('p => p.data[0].y')
    assert chart_order == ['Alex Smith', 'Morgan Lee', MISSING_SUBMITTER]
    disclosure = page.locator('[data-chart-data="plot-owner-workload"]')
    disclosure.locator('summary').click()
    rows = disclosure.locator('tbody tr:visible').evaluate_all(
        'trs => trs.map(tr => Array.from(tr.querySelectorAll("td")).map(td => td.textContent.trim()))'
    )
    assert rows == [['Alex Smith', '2'], ['Morgan Lee', '1'], [MISSING_SUBMITTER, '3']]
