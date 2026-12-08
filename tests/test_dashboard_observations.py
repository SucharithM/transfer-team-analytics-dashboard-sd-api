"""Search, filtering and print preservation for observations."""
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
    search = page.get_by_label('Search Package ID or Item Label', exact=True)
    search.fill(' ALPHA ')
    rows = page.locator('.observation-table tbody tr:visible')
    expect(rows).to_have_count(2)
    page.get_by_label('Observation reason', exact=True).select_option(label='Idle >= 3 days')
    expect(rows).to_have_count(1)
    expect(page.locator('.table-summary')).to_have_text('Showing 1 of 3 case observations.')
    page.emulate_media(media='print')
    expect(rows).to_have_count(3)
    page.emulate_media(media='screen')
    expect(rows).to_have_count(1)
    search.fill('absent')
    expect(page.locator('#observation-no-matches')).to_be_visible()
    page.get_by_role('button', name='Clear filters', exact=True).click()
    expect(rows).to_have_count(3)


def test_item_label_and_all_filters_intersect(page, tmp_path):
    cases = [_case('A', age_days=30, idle_days=8, item_label='Student Alpha', owner='One', status='InProgress'),
             _case('B', age_days=30, idle_days=8, item_label='Student Beta', owner='Two', status='NeedsReview')]
    path = render_dashboard(df=pd.DataFrame(cases), analytics=_analytics(cases), history=pd.DataFrame(),
        owner_history=pd.DataFrame(), output_path=tmp_path / 'filters.html')
    _open(page, path)
    _select_tab(page, 'exceptions-panel')
    page.get_by_label('Search Package ID or Item Label', exact=True).fill(' ALPHA ')
    rows = page.locator('.observation-table tbody tr:visible')
    expect(rows).to_have_count(1)
    page.get_by_label('Status', exact=True).select_option(label='In Progress')
    page.get_by_label('Submitter', exact=True).select_option(label='One')
    page.get_by_label('Workflow Step', exact=True).select_option(label='Transcript Evaluator')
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
