"""Search, triage filtering, sorting, and print preservation for observations."""
import pandas as pd
from playwright.sync_api import expect
from workflow_dashboard.dashboard_html import render_dashboard
from .test_age_idle_action_matrix import _case, _analytics
from .test_dashboard_pdf import _open, _select_tab, _settled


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
    def ids():
        return page.locator('.observation-table tbody tr td[data-field="record_id"]').all_inner_texts()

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
    _settled(page)
    scroll = page.locator('#problem-rows-table .table-scroll')
    table = page.locator('.observation-table')

    # Wide desktop: table fills 100% of scroll container with zero horizontal scroll or sticky divider.
    page.set_viewport_size({'width': 2560, 'height': 1080})
    _settled(page)
    assert scroll.evaluate(
        's => s.querySelector(".observation-table").getBoundingClientRect().width >= s.clientWidth - 1'
    )
    assert scroll.evaluate('s => s.scrollWidth <= s.clientWidth + 1')
    assert not scroll.evaluate('s => s.classList.contains("is-scrolled-x")')

    # Standard desktop: divider is hidden at scrollLeft=0, appears when scrolled horizontally.
    page.set_viewport_size({'width': 1440, 'height': 900})
    _settled(page)
    assert not scroll.evaluate('s => s.classList.contains("is-scrolled-x")')
    scroll.evaluate('s => { s.scrollLeft = 240; s.dispatchEvent(new Event("scroll")); }')
    assert scroll.evaluate('s => s.classList.contains("is-scrolled-x")')
    # Timestamps stay on a single line without orphan timezone wrapping.
    for field in ('submitted_at', 'last_activity_at'):
        assert table.locator(f'tbody td[data-field="{field}"]').first.evaluate("""cell => {
          const r = document.createRange(); r.selectNodeContents(cell);
          return r.getClientRects().length === 1;
        }""")


def test_overview_review_all_action_clears_filters_and_preserves_sort_order(page, tmp_path):
    cases = [
        _case(
            'Alpha-1',
            age_days=30,
            idle_days=8,
            step_name='Transcript Evaluator',
            status='InProgress',
            owner='Alex Smith',
        ),
        _case(
            'Alpha-2',
            age_days=20,
            idle_days=1,
            step_name='Faculty Evaluator - Initial Review',
            status='NeedsReview',
            owner='Morgan Lee',
        ),
        _case(
            'Beta-1',
            age_days=25,
            idle_days=9,
            step_name='Transcript Evaluator',
            status='InProgress',
            owner='Alex Smith',
        ),
    ]
    data = pd.DataFrame(cases)
    path = render_dashboard(
        df=data,
        analytics=_analytics(cases),
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / 'review-all-reset.html',
    )
    _open(page, path)
    _select_tab(page, 'exceptions-panel')

    # Switch to a non-default sort order (Package ID descending) to verify sort is preserved.
    page.locator('th[data-field="record_id"] .table-sort-button').click()
    page.locator('th[data-field="record_id"] .table-sort-button').click()
    expect(page.locator('th[data-field="record_id"]')).to_have_attribute('aria-sort', 'descending')
    def ids():
        return page.locator('.observation-table tbody tr:visible td[data-field="record_id"]').all_inner_texts()

    assert ids() == ['Beta-1', 'Alpha-2', 'Alpha-1']

    rows = page.locator('.observation-table tbody tr:visible')
    search = page.get_by_label('Search', exact=True)
    step_select = page.get_by_label('Workflow step', exact=True)
    status_select = page.get_by_label('Status', exact=True)
    owner_select = page.get_by_label('Submitter', exact=True)
    clear_button = page.get_by_role('button', name='Clear filters', exact=True)
    idle_triage = page.locator('[data-reason-filter="Idle >= 3 days"]')
    all_triage = page.locator('[data-reason-filter=""]')
    summary = page.locator('#problem-rows-table .table-summary')

    # Combine search, reason, and all three dropdowns, then force an empty result.
    search.fill('alpha')
    idle_triage.click()
    step_select.select_option('Transcript Evaluator')
    status_select.select_option('In Progress')
    owner_select.select_option('Alex Smith')
    expect(rows).to_have_count(1)
    expect(summary).to_have_text('Showing 1 of 3 observations')

    search.fill('no-such-case')
    expect(rows).to_have_count(0)
    expect(page.locator('#observation-no-matches')).to_be_visible()
    expect(summary).to_have_text('Showing 0 of 3 observations')
    expect(clear_button).to_be_enabled()

    # Print preserves active filters on screen.
    page.emulate_media(media='print')
    expect(rows).to_have_count(3)
    page.emulate_media(media='screen')
    expect(rows).to_have_count(0)

    # Ordinary tab switch preserves active filters.
    _select_tab(page, 'overview-panel')
    _select_tab(page, 'exceptions-panel')
    expect(rows).to_have_count(0)
    expect(search).to_have_value('no-such-case')

    # KPI "View list" link shares #problem-rows-table but must preserve active filters.
    _select_tab(page, 'overview-panel')
    page.locator('.kpi-link').click()
    expect(page.locator('#exceptions-panel')).to_be_visible()
    expect(page.locator('#problem-rows-table')).to_be_focused()
    expect(rows).to_have_count(0)
    expect(search).to_have_value('no-such-case')

    # Overview "Review all observations" (mouse click) clears all filters and preserves sort order.
    _select_tab(page, 'overview-panel')
    review_all = page.locator('.overview-action[href="#problem-rows-table"]')
    review_all.click()
    expect(page.locator('#exceptions-panel')).to_be_visible()
    expect(page.locator('#problem-rows-table')).to_be_focused()
    expect(rows).to_have_count(3)
    expect(summary).to_have_text('Showing 3 of 3 observations')
    expect(page.locator('#observation-no-matches')).to_be_hidden()
    expect(search).to_have_value('')
    expect(step_select).to_have_value('')
    expect(status_select).to_have_value('')
    expect(owner_select).to_have_value('')
    expect(all_triage).to_have_attribute('aria-pressed', 'true')
    expect(idle_triage).to_have_attribute('aria-pressed', 'false')
    expect(clear_button).to_be_disabled()
    expect(page.locator('th[data-field="record_id"]')).to_have_attribute('aria-sort', 'descending')
    assert ids() == ['Beta-1', 'Alpha-2', 'Alpha-1']

    # Re-filter, then activate "Review all observations" via keyboard Enter.
    search.fill('Beta')
    idle_triage.click()
    owner_select.select_option('Alex Smith')
    expect(rows).to_have_count(1)
    _select_tab(page, 'overview-panel')
    review_all.focus()
    page.keyboard.press('Enter')
    expect(page.locator('#exceptions-panel')).to_be_visible()
    expect(page.locator('#problem-rows-table')).to_be_focused()
    expect(rows).to_have_count(3)
    expect(summary).to_have_text('Showing 3 of 3 observations')
    expect(clear_button).to_be_disabled()
    assert ids() == ['Beta-1', 'Alpha-2', 'Alpha-1']

    # Back/Forward history navigation to #problem-rows-table must preserve filters.
    search.fill('Alpha-1')
    expect(rows).to_have_count(1)
    _select_tab(page, 'trends-panel')
    page.go_back()
    expect(page.locator('#exceptions-panel')).to_be_visible()
    expect(rows).to_have_count(1)
    expect(search).to_have_value('Alpha-1')


def test_submitter_filter_and_sort_group_variants_using_full_population(page, tmp_path):
    cases = [
        _case('Done-Alex', age_days=20, idle_days=10, step_name='End', status='Completed', terminal=True, owner='Alex Smith'),
        _case('Obs-Alex-1', age_days=30, idle_days=8, owner='  alex   smith '),
        _case('Obs-Alex-2', age_days=25, idle_days=7, owner='alex  smith'),
        _case('Obs-Distinct', age_days=22, idle_days=6, owner='Alex Smithe'),
        _case('Obs-Blank', age_days=18, idle_days=5, owner=None),
    ]
    data = pd.DataFrame(cases)
    path = render_dashboard(
        df=data,
        analytics=_analytics(cases),
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / 'submitter-variants.html',
    )
    _open(page, path)
    _select_tab(page, 'exceptions-panel')

    owner_select = page.get_by_label('Submitter', exact=True)
    option_values = owner_select.locator('option').evaluate_all('opts => opts.map(o => o.value)')
    assert option_values == ['', 'Alex Smith', 'Alex Smithe', 'Missing Name Data']

    rows = page.locator('.observation-table tbody tr:visible')
    owner_select.select_option('Alex Smith')
    expect(rows).to_have_count(2)
    assert sorted(rows.locator('td[data-field="record_id"]').all_inner_texts()) == ['Obs-Alex-1', 'Obs-Alex-2']

    owner_select.select_option('Alex Smithe')
    expect(rows).to_have_count(1)
    assert rows.locator('td[data-field="record_id"]').all_inner_texts() == ['Obs-Distinct']

    owner_select.select_option('Missing Name Data')
    expect(rows).to_have_count(1)
    assert rows.locator('td[data-field="record_id"]').all_inner_texts() == ['Obs-Blank']

    # Clearing and sorting by Submitter groups canonical Alex Smith rows ahead of Alex Smithe.
    page.get_by_role('button', name='Clear filters', exact=True).click()
    page.locator('th[data-field="owner"] .table-sort-button').click()
    ordered_ids = page.locator('.observation-table tbody tr td[data-field="record_id"]').all_inner_texts()
    assert ordered_ids[:3] == ['Obs-Alex-1', 'Obs-Alex-2', 'Obs-Distinct']

    # Staff drilldown matches the exact same canonical Alex Smith group.
    _select_tab(page, 'staff-panel')
    page.locator('#staff-volume-inspect').select_option('Alex Smith')
    expect(page.locator('#staff-volume-drilldown-rows tr')).to_have_count(2)
    assert sorted(
        page.locator('#staff-volume-drilldown-rows td:first-child').all_inner_texts()
    ) == ['Obs-Alex-1', 'Obs-Alex-2']


def test_observation_triage_and_reason_tag_semantic_colors(page, tmp_path):
    cases = [
        _case('Timing-1', age_days=30, idle_days=8, owner='Alex Smith'),
        _case('Data-1', age_days=2, idle_days=1, owner=None),
    ]
    path = render_dashboard(
        df=pd.DataFrame(cases),
        analytics=_analytics(cases),
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / 'semantic-colors.html',
    )
    _open(page, path)
    _select_tab(page, 'exceptions-panel')

    all_btn = page.locator('[data-reason-filter=""]')
    timing_btn = page.locator('[data-reason-kind="timing"].observation-triage-button').first
    data_btn = page.locator('[data-reason-kind="data"].observation-triage-button').first

    # Unselected timing dot uses warm amber (--status-review-text); data dot uses rust-red (--action-risk-text).
    assert timing_btn.locator('.observation-triage-dot').evaluate(
        'el => getComputedStyle(el).backgroundColor'
    ) == 'rgb(124, 74, 18)'
    assert data_btn.locator('.observation-triage-dot').evaluate(
        'el => getComputedStyle(el).backgroundColor'
    ) == 'rgb(140, 45, 37)'
    # "All observations" stays primary blue when selected.
    assert all_btn.evaluate('el => getComputedStyle(el).borderColor') == 'rgb(0, 57, 110)'

    # Selecting a timing chip applies warm amber tint, border, text, and dot.
    timing_btn.click()
    expect(timing_btn).to_have_attribute('aria-pressed', 'true')
    expect(timing_btn).to_have_css('background-color', 'rgb(254, 246, 231)')
    expect(timing_btn).to_have_css('border-color', 'rgb(124, 74, 18)')
    expect(timing_btn).to_have_css('color', 'rgb(124, 74, 18)')
    expect(timing_btn.locator('.observation-triage-dot')).to_have_css(
        'background-color', 'rgb(124, 74, 18)'
    )

    # Selecting a data chip applies rust-red tint, border, text, and dot.
    data_btn.click()
    expect(data_btn).to_have_attribute('aria-pressed', 'true')
    expect(data_btn).to_have_css('background-color', 'rgb(253, 244, 243)')
    expect(data_btn).to_have_css('border-color', 'rgb(140, 45, 37)')
    expect(data_btn).to_have_css('color', 'rgb(140, 45, 37)')
    expect(data_btn.locator('.observation-triage-dot')).to_have_css(
        'background-color', 'rgb(140, 45, 37)'
    )

    # Table reason badges mirror the exact same amber (timing) and rust-red (data) semantics.
    all_btn.click()
    timing_tag = page.locator('.observation-reason-tag[data-reason-kind="timing"]').first
    data_tag = page.locator('.observation-reason-tag[data-reason-kind="data"]').first
    assert timing_tag.evaluate(
        'el => ({ bg: getComputedStyle(el).backgroundColor, color: getComputedStyle(el).color })'
    ) == {'bg': 'rgb(254, 246, 231)', 'color': 'rgb(124, 74, 18)'}
    assert data_tag.evaluate(
        'el => ({ bg: getComputedStyle(el).backgroundColor, color: getComputedStyle(el).color })'
    ) == {'bg': 'rgb(253, 244, 243)', 'color': 'rgb(140, 45, 37)'}

