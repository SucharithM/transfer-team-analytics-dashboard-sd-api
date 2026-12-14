"""Search, triage filtering, sorting, and print preservation for observations."""
import pandas as pd
from playwright.sync_api import expect
from workflow_dashboard.dashboard_html import render_dashboard
from .test_age_idle_action_matrix import _case, _analytics
from .test_dashboard_pdf import _open, _select_tab, browser, page  # noqa: F401


def test_observation_filters_combine_and_print_all_rows(page, tmp_path):
    cases = [_case('Alpha-1', age_days=30, idle_days=8),
             _case('alpha-2', age_days=30, idle_days=1),
             _case('Beta-1', age_days=2, idle_days=8)]
    data = pd.DataFrame(cases)
    path = render_dashboard(df=data, analytics=_analytics(cases), history=pd.DataFrame(),
        owner_history=pd.DataFrame(), output_path=tmp_path / 'observations.html')
    _open(page, path)
    _select_tab(page, 'exceptions-panel')
    clear_button = page.get_by_role('button', name='Clear filters', exact=True)
    expect(clear_button).to_be_disabled()
    search = page.get_by_label('Search', exact=True)
    search.fill(' ALPHA ')
    expect(clear_button).to_be_enabled()
    rows = page.locator('.observation-table tbody tr:visible')
    expect(rows).to_have_count(2)
    idle_triage = page.locator('[data-reason-filter="Idle >= 3 days"]')
    expect(idle_triage).to_contain_text('Idle ≥ 3 days')
    idle_triage.click()
    expect(idle_triage).to_have_attribute('aria-pressed', 'true')
    expect(rows).to_have_count(1)
    expect(page.locator('#problem-rows-table .table-summary')).to_have_text('Showing 1 of 3 observations')
    page.emulate_media(media='print')
    expect(rows).to_have_count(3)
    expect(page.locator('#observation-triage')).to_be_hidden()
    page.emulate_media(media='screen')
    expect(rows).to_have_count(1)
    # Clicking the active triage reason again toggles back to All observations.
    idle_triage.click()
    expect(idle_triage).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('[data-reason-filter=""]')).to_have_attribute('aria-pressed', 'true')
    expect(rows).to_have_count(2)
    search.fill('absent')
    expect(page.locator('#observation-no-matches')).to_be_visible()
    clear_button.click()
    expect(rows).to_have_count(3)
    expect(clear_button).to_be_disabled()


def test_item_label_and_all_filters_intersect(page, tmp_path):
    cases = [_case('A', age_days=30, idle_days=8, item_label='Student Alpha', owner='One', status='InProgress'),
             _case('B', age_days=30, idle_days=8, item_label='Student Beta', owner='Two', status='NeedsReview')]
    path = render_dashboard(df=pd.DataFrame(cases), analytics=_analytics(cases), history=pd.DataFrame(),
        owner_history=pd.DataFrame(), output_path=tmp_path / 'filters.html')
    _open(page, path)
    _select_tab(page, 'exceptions-panel')
    page.get_by_label('Search', exact=True).fill(' ALPHA ')
    rows = page.locator('.observation-table tbody tr:visible')
    expect(rows).to_have_count(1)
    page.get_by_label('Status', exact=True).select_option(label='In Progress')
    page.get_by_label('Submitter', exact=True).select_option(label='One')
    page.get_by_label('Workflow step', exact=True).select_option(label='Transcript Evaluator')
    expect(rows).to_have_count(1)
    page.get_by_label('Status', exact=True).select_option(label='Needs Review')
    expect(rows).to_have_count(0)
    page.get_by_role('button', name='Clear filters', exact=True).click()
    expect(rows).to_have_count(2)
    for width in (1440, 768):
        page.set_viewport_size({'width': width, 'height': 900})
        scroll = page.locator('#problem-rows-table .table-scroll')
        scroll.evaluate('e => e.scrollLeft = 900')
        assert page.locator('td[data-field="record_id"]').first.evaluate('e => getComputedStyle(e).position') == 'sticky'
        expected = 'sticky' if width >= 1024 else 'static'
        assert page.locator('td[data-field="item_label"]').first.evaluate('e => getComputedStyle(e).position') == expected


def test_observation_columns_sort_with_missing_values_last(page, tmp_path):
    cases = [
        _case('C-1', age_days=15, idle_days=9, owner='Zoe'),
        _case('A-1', age_days=40, idle_days=1, owner='Alex'),
        _case('B-1', age_days=None, idle_days=5, owner='Morgan'),
    ]
    data = pd.DataFrame(cases)
    analytics = _analytics(cases)
    # Include all 3 cases as observations so missing age_days is also present.
    analytics = analytics.__class__(
        **{
            **analytics.__dict__,
            'exceptions': data.assign(exception_reasons='Idle >= 3 days'),
        }
    )
    path = render_dashboard(
        df=data,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / 'sort.html',
    )
    _open(page, path)
    _select_tab(page, 'exceptions-panel')
    ids = lambda: page.locator('.observation-table tbody tr td[data-field="record_id"]').all_inner_texts()
    # Default sort is Case age descending with missing last.
    assert ids() == ['A-1', 'C-1', 'B-1']
    # Sort by Idle time (numeric defaults to descending).
    page.locator('th[data-field="idle_days"] .table-sort-button').click()
    expect(page.locator('th[data-field="idle_days"]')).to_have_attribute('aria-sort', 'descending')
    assert ids() == ['C-1', 'B-1', 'A-1']
    # Toggle Idle time to ascending.
    page.locator('th[data-field="idle_days"] .table-sort-button').click()
    expect(page.locator('th[data-field="idle_days"]')).to_have_attribute('aria-sort', 'ascending')
    assert ids() == ['A-1', 'B-1', 'C-1']
    # Sort by Case age ascending keeps missing age last.
    page.locator('th[data-field="age_days"] .table-sort-button').click()
    page.locator('th[data-field="age_days"] .table-sort-button').click()
    expect(page.locator('th[data-field="age_days"]')).to_have_attribute('aria-sort', 'ascending')
    assert ids() == ['C-1', 'A-1', 'B-1']
    # Sort by Submitter (text defaults to ascending).
    page.locator('th[data-field="owner"] .table-sort-button').click()
    expect(page.locator('th[data-field="owner"]')).to_have_attribute('aria-sort', 'ascending')
    assert ids() == ['A-1', 'B-1', 'C-1']


def test_observation_table_fills_wide_viewports_and_gates_sticky_divider(page, tmp_path):
    cases = [_case('Alpha-1', age_days=30, idle_days=8), _case('Beta-1', age_days=20, idle_days=4)]
    path = render_dashboard(
        df=pd.DataFrame(cases),
        analytics=_analytics(cases),
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / 'wide.html',
    )
    _open(page, path)
    _select_tab(page, 'exceptions-panel')
    scroll = page.locator('#problem-rows-table .table-scroll')
    table = page.locator('.observation-table')

    # Wide desktop: table fills 100% of scroll container with zero horizontal scroll or sticky divider.
    page.set_viewport_size({'width': 2560, 'height': 1080})
    assert table.evaluate('t => t.getBoundingClientRect().width') >= scroll.evaluate('s => s.clientWidth') - 1
    assert scroll.evaluate('s => s.scrollWidth <= s.clientWidth + 1')
    assert not scroll.evaluate('s => s.classList.contains("is-scrolled-x")')

    # Standard desktop: divider is hidden at scrollLeft=0, appears when scrolled horizontally.
    page.set_viewport_size({'width': 1440, 'height': 900})
    assert not scroll.evaluate('s => s.classList.contains("is-scrolled-x")')
    scroll.evaluate('s => { s.scrollLeft = 240; s.dispatchEvent(new Event("scroll")); }')
    assert scroll.evaluate('s => s.classList.contains("is-scrolled-x")')
    # Timestamps stay on a single line without orphan timezone wrapping.
    for field in ('submitted_at', 'last_activity_at'):
        assert table.locator(f'tbody td[data-field="{field}"]').first.evaluate("""cell => {
          const r = document.createRange(); r.selectNodeContents(cell);
          return r.getClientRects().length === 1;
        }""")

