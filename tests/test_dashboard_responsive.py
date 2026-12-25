"""Mobile navigation, scroll indicators, responsive audit fixes, and Plotly touch behavior."""
import pytest
from playwright.sync_api import expect

from .test_dashboard_pdf import _open, _settled


def _open_mobile_drawer(page):
    toggle = page.locator('#toggle-report-navigation')
    expect(toggle).to_be_visible()
    if toggle.get_attribute('aria-expanded') == 'false':
        toggle.click()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    expect(page.locator('#report-navigation-drawer')).to_have_class(
        'dashboard-sidebar is-drawer-open'
    )


def _select_mobile_section(page, panel_id):
    _open_mobile_drawer(page)
    link = page.locator(f'#tab-{panel_id}')
    link.scroll_into_view_if_needed()
    link.click()
    expect(page.locator('#toggle-report-navigation')).to_have_attribute('aria-expanded', 'false')
    expect(page.locator(f'#{panel_id}')).to_be_visible()


def _cdp_touch_swipe(page, x1, y1, x2, y2, steps=8):
    cdp = page.context.new_cdp_session(page)
    cdp.send('Input.dispatchTouchEvent', {
        'type': 'touchStart',
        'touchPoints': [{'x': x1, 'y': y1, 'id': 1}],
    })
    for i in range(1, steps + 1):
        t = i / steps
        cdp.send('Input.dispatchTouchEvent', {
            'type': 'touchMove',
            'touchPoints': [{'x': x1 + (x2 - x1) * t, 'y': y1 + (y2 - y1) * t, 'id': 1}],
        })
    cdp.send('Input.dispatchTouchEvent', {
        'type': 'touchEnd',
        'touchPoints': [],
    })
    cdp.detach()


def test_mobile_navigation_and_supporting_metrics(page, cached_report_paths):
    page.set_viewport_size({'width': 320, 'height': 900})
    _open(page, cached_report_paths['stress'])
    toggle = page.locator('#toggle-report-navigation')
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    assert page.locator('.kpi:visible').count() == 4
    assert page.locator('#toggle-supporting-metrics').bounding_box()['height'] <= 60
    assert page.locator('#plot-overview-steps').bounding_box()['width'] >= 480
    page.locator('#toggle-supporting-metrics').click()
    assert page.locator('.kpi:visible').count() == 8
    toggle.click()
    page.locator('#tab-risk-panel').click()
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    expect(page.locator('#risk-title')).to_be_focused()
    toggle.click()
    page.keyboard.press('Escape')
    expect(toggle).to_be_focused()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.set_viewport_size({'width': 1440, 'height': 900})
    expect(toggle).to_be_hidden()
    expect(page.locator('#tab-overview-panel')).to_be_visible()


def test_escape_dismisses_tooltip_before_mobile_menu(page, cached_report_paths):
    page.set_viewport_size({'width': 390, 'height': 900})
    _open(page, cached_report_paths['sample'])
    toggle = page.locator('#toggle-report-navigation')
    toggle.click()
    page.locator('#save-pdf').focus()
    expect(page.locator('#pdf-export-hint')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#pdf-export-hint')).to_be_hidden()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    page.keyboard.press('Escape')
    expect(toggle).to_have_attribute('aria-expanded', 'false')


@pytest.mark.parametrize(
    'viewport',
    [
        {'width': 360, 'height': 780},
        {'width': 375, 'height': 812},
        {'width': 393, 'height': 852},
        {'width': 412, 'height': 915},
        {'width': 440, 'height': 956},
        {'width': 844, 'height': 390},
        {'width': 915, 'height': 412},
        {'width': 956, 'height': 440},
    ],
)
def test_sticky_mobile_bar_and_slide_over_drawer_across_phone_viewports(
    browser, cached_report_paths, viewport
):
    with browser.new_context(
        has_touch=True, is_mobile=True, viewport=viewport, offline=True
    ) as context:
        page = context.new_page()
        _open(page, cached_report_paths['sample'])

        bar = page.locator('#mobile-nav-bar')
        toggle = page.locator('#toggle-report-navigation')
        backdrop = page.locator('#mobile-nav-backdrop')
        close_btn = page.locator('#close-report-navigation')

        expect(bar).to_be_visible()
        assert bar.evaluate('el => getComputedStyle(el).position') == 'sticky'
        expect(toggle.locator('.mobile-nav-icon')).to_be_visible()
        expect(page.locator('#current-report-section')).to_have_text('Dashboard Overview')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

        # Open drawer: all 7 tabs + utilities reachable, backdrop visible.
        _open_mobile_drawer(page)
        expect(backdrop).to_be_visible()
        expect(page.locator('#drawer-header')).to_be_visible()
        expect(page.locator('[data-tab-list="sections"] a')).to_have_count(7)
        page.locator('#show-workflow-guide').scroll_into_view_if_needed()
        expect(page.locator('#show-workflow-guide')).to_be_visible()
        expect(page.locator('#save-pdf')).to_be_visible()
        # Sticky drawer header remains reachable at the top even after scrolling the drawer.
        assert page.locator('#drawer-header').bounding_box()['y'] >= -1
        expect(close_btn).to_be_visible()

        # Close via close button restores focus to trigger.
        close_btn.click()
        expect(toggle).to_have_attribute('aria-expanded', 'false')
        expect(backdrop).to_be_hidden()
        expect(toggle).to_be_focused()

        # Open again and dismiss via backdrop click.
        _open_mobile_drawer(page)
        page.mouse.click(viewport['width'] - 8, viewport['height'] // 2)
        expect(toggle).to_have_attribute('aria-expanded', 'false')
        expect(backdrop).to_be_hidden()
        expect(toggle).to_be_focused()

        # Navigate to Risk Overview from drawer.
        _select_mobile_section(page, 'risk-panel')
        expect(page.locator('#current-report-section')).to_have_text('Risk Overview')
        expect(page.locator('#risk-title')).to_be_focused()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_short_height_desktop_keeps_sidebar_not_drawer(browser, cached_report_paths):
    with browser.new_context(
        has_touch=False,
        is_mobile=False,
        viewport={'width': 1440, 'height': 400},
        offline=True,
    ) as context:
        page = context.new_page()
        _open(page, cached_report_paths['sample'])
        expect(page.locator('#mobile-nav-bar')).to_be_hidden()
        expect(page.locator('#toggle-report-navigation')).to_be_hidden()
        sidebar = page.locator('.dashboard-sidebar').bounding_box()
        assert sidebar['x'] == pytest.approx(0, abs=1)
        assert sidebar['width'] == 240
        expect(page.locator('#tab-overview-panel')).to_be_visible()


def test_always_visible_scroll_indicators_and_track_interaction(browser, cached_report_paths):
    with browser.new_context(
        has_touch=True,
        is_mobile=True,
        viewport={'width': 412, 'height': 915},
        offline=True,
    ) as context:
        page = context.new_page()
        _open(page, cached_report_paths['sample'])

        # Portrait-fit time-series chart has no horizontal overflow -> scroll indicator stays hidden.
        completions_shell = page.locator('#plot-overview-completions').locator(
            'xpath=ancestor::div[contains(@class,"scroll-shell")][1]'
        )
        expect(completions_shell.locator('.scroll-indicator')).to_be_hidden()

        # Wide chart (aging matrix) wraps in .scrollable-chart and shows scroll indicator.
        _select_mobile_section(page, 'operations-panel')
        page.locator('#tab-aging-panel').click()
        _settled(page)
        matrix_shell = page.locator('#plot-workflow-aging-matrix').locator(
            'xpath=ancestor::div[contains(@class,"scroll-shell")][1]'
        )
        expect(matrix_shell.locator('.scroll-indicator')).to_be_visible()
        expect(matrix_shell.locator('.scroll-hint')).to_have_text('Scroll chart →')

        # Evaluation Types table & its drilldown show scroll indicators.
        _select_mobile_section(page, 'evaluation-types-panel')
        eval_shell = page.locator('#evaluation-type-summary-table .scroll-shell').first
        expect(eval_shell.locator('.scroll-indicator')).to_be_visible()
        page.locator('#evaluation-type-summary-table .eval-type-trigger').first.click()
        expect(page.locator('#evaluation-type-drilldown')).to_be_visible()
        expect(page.locator('#evaluation-type-drilldown .scroll-indicator')).to_be_visible()

        # Observations table scroll indicator syncs thumb position and responds to track click.
        _select_mobile_section(page, 'exceptions-panel')
        obs_shell = page.locator('#problem-rows-table .scroll-shell').first
        obs_scroller = page.locator('#problem-rows-table .table-scroll')
        indicator = obs_shell.locator('.scroll-indicator')
        expect(indicator).to_be_visible()
        expect(obs_shell).to_have_attribute('data-sticky-left', 'true')
        expect(obs_shell.locator('.scroll-hint')).to_have_text('Swipe to scroll →')

        track = obs_shell.locator('.scroll-track')
        track_box = track.bounding_box()
        page.mouse.click(track_box['x'] + track_box['width'] * 0.75, track_box['y'] + track_box['height'] / 2)
        page.wait_for_function("() => document.querySelector('#problem-rows-table .table-scroll').scrollLeft > 50")
        thumb_left = obs_shell.locator('.scroll-thumb').evaluate(
            "el => parseFloat(el.style.getPropertyValue('--scroll-thumb-left'))"
        )
        assert thumb_left > 0
        assert obs_scroller.evaluate('s => s.scrollLeft > 0')

        # Scroll to end updates hint to "← Scroll back".
        obs_scroller.evaluate('s => { s.scrollLeft = s.scrollWidth; s.dispatchEvent(new Event("scroll")); }')
        expect(obs_shell.locator('.scroll-hint')).to_have_text('← Scroll back')

        # Print hides scroll indicators and mobile bar.
        page.emulate_media(media='print')
        expect(indicator).to_be_hidden()
        expect(page.locator('#mobile-nav-bar')).to_be_hidden()
        page.emulate_media(media='screen')


@pytest.mark.parametrize('viewport', [{'width': 360, 'height': 780}, {'width': 412, 'height': 915}])
def test_mobile_responsive_audit_fixes(browser, cached_report_paths, viewport):
    with browser.new_context(
        has_touch=True, is_mobile=True, viewport=viewport, offline=True
    ) as context:
        page = context.new_page()
        _open(page, cached_report_paths['sample'])

        # Card horizontal padding is 12px at <= 520px (not overridden to 24px).
        card_padding = page.locator('.overview-charts .chart-container').first.evaluate(
            'el => ({ left: getComputedStyle(el).paddingLeft, right: getComputedStyle(el).paddingRight })'
        )
        assert card_padding == {'left': '12px', 'right': '12px'}

        # Modebar hidden on coarse-pointer phone viewport.
        assert page.locator('.chart-container .modebar-container').first.evaluate(
            'el => getComputedStyle(el).display'
        ) == 'none'

        # Portrait-fit time-series charts fit without horizontal scroll.
        assert page.locator('#plot-overview-completions').locator(
            'xpath=ancestor::div[contains(@class,"scrollable-chart")][1]'
        ).evaluate('el => el.scrollWidth <= el.clientWidth + 2')

        # Aging by step has >= 600px plot width and workflow_aging_matrix is inside .scrollable-chart.
        _select_mobile_section(page, 'operations-panel')
        page.locator('#tab-aging-panel').click()
        _settled(page)
        assert page.locator('#plot-aging-by-step').bounding_box()['width'] >= 599
        assert page.locator('#plot-workflow-aging-matrix').locator(
            'xpath=ancestor::div[contains(@class,"scrollable-chart")][1]'
        ).count() == 1

        # Trends time-series charts fit portrait width cleanly & sticky subtab clears mobile nav bar.
        _select_mobile_section(page, 'trends-panel')
        _settled(page)
        assert page.locator('#plot-daily-closures').locator(
            'xpath=ancestor::div[contains(@class,"scrollable-chart")][1]'
        ).evaluate('el => el.scrollWidth <= el.clientWidth + 2')
        page.evaluate('() => window.scrollTo(0, 400)')
        nav_box = page.locator('#mobile-nav-bar').bounding_box()
        subtab_box = page.locator('#trends-tabs').bounding_box()
        assert subtab_box['y'] >= nav_box['y'] + nav_box['height'] - 1

        # Risk drilldown close button stays compact (not stretched full-width) at <= 640px.
        _select_mobile_section(page, 'risk-panel')
        page.locator('[data-action-bucket]:not([disabled])').first.click()
        expect(page.locator('#age-idle-action-drilldown')).to_be_visible()
        assert page.locator('#age-idle-action-clear').bounding_box()['width'] < 160

        # Print resets #plot-aging-by-step min-width even from a mobile viewport.
        _select_mobile_section(page, 'operations-panel')
        page.locator('#tab-aging-panel').click()
        _settled(page)
        page.emulate_media(media='print')
        assert page.locator('#plot-aging-by-step').evaluate('el => getComputedStyle(el).minWidth') == '0px'
        page.emulate_media(media='screen')

        # Staff drilldown header does not clip on narrow phones.
        _select_mobile_section(page, 'staff-panel')
        page.locator('#staff-volume-inspect').select_option(index=1)
        expect(page.locator('#staff-volume-drilldown')).to_be_visible()
        assert page.locator('#staff-volume-drilldown .action-drilldown-heading').evaluate(
            'el => el.scrollWidth <= el.clientWidth + 1'
        )
        assert page.locator('#staff-volume-drilldown .eval-filter-button').first.bounding_box()['height'] >= 44
        assert page.locator('#staff-volume-drilldown-clear').bounding_box()['height'] >= 44

        # Observations: 108px sticky Package ID, >= 44px coarse targets, 16px anti-zoom inputs.
        _select_mobile_section(page, 'exceptions-panel')
        assert page.locator('#problem-rows-table col[data-field="record_id"]').evaluate(
            'c => Math.round(c.getBoundingClientRect().width)'
        ) == 108
        assert page.locator('.observation-triage-button').first.bounding_box()['height'] >= 44
        assert page.locator('.observation-controls input').first.bounding_box()['height'] >= 44
        assert page.locator('.observation-controls select').first.bounding_box()['height'] >= 44
        assert page.locator('.observation-clear-button').bounding_box()['height'] >= 44
        assert page.locator('.observation-controls input').first.evaluate(
            'el => getComputedStyle(el).fontSize'
        ) == '16px'
        assert page.locator('.observation-controls select').first.evaluate(
            'el => getComputedStyle(el).fontSize'
        ) == '16px'


def test_plotly_touch_scroll_lock_and_opt_in_risk_zoom(browser, cached_report_paths):
    with browser.new_context(
        has_touch=True,
        is_mobile=True,
        viewport={'width': 412, 'height': 915},
        offline=True,
    ) as context:
        page = context.new_page()
        _open(page, cached_report_paths['sample'])

        # All 14 Plotly charts are scroll-locked on touch.
        locked = page.evaluate("""() => Array.from(document.querySelectorAll('.chart-container .js-plotly-plot')).map(p => ({
          id: p.id,
          attr: p.dataset.touchScrollLocked,
          dragmode: p._fullLayout && p._fullLayout.dragmode,
          xFixed: p._fullLayout && p._fullLayout.xaxis && p._fullLayout.xaxis.fixedrange,
          yFixed: p._fullLayout && p._fullLayout.yaxis && p._fullLayout.yaxis.fixedrange,
        }))""")
        assert len(locked) == 14
        for item in locked:
            assert item['attr'] == 'true', item
            assert item['dragmode'] is False, item
            assert item['xFixed'] is True, item
            assert item['yFixed'] is True, item

        # Vertical touch swipe on a Plotly chart scrolls the page without changing chart axis ranges.
        completions = page.locator('#plot-overview-completions')
        completions.scroll_into_view_if_needed()
        box = completions.bounding_box()
        before_y = page.evaluate('() => window.scrollY')
        before_ranges = completions.evaluate(
            'p => ({ x: p._fullLayout.xaxis.range.slice(), y: p._fullLayout.yaxis.range.slice() })'
        )
        _cdp_touch_swipe(
            page,
            box['x'] + box['width'] / 2,
            box['y'] + box['height'] * 0.75,
            box['x'] + box['width'] / 2,
            box['y'] + box['height'] * 0.2,
        )
        page.wait_for_function('y => window.scrollY > y + 20', arg=before_y)
        after_ranges = completions.evaluate(
            'p => ({ x: p._fullLayout.xaxis.range.slice(), y: p._fullLayout.yaxis.range.slice() })'
        )
        assert after_ranges == before_ranges

        # Horizontal touch swipe on a wide Plotly chart scrolls its .scrollable-chart container.
        steps_plot = page.locator('#plot-overview-steps')
        steps_plot.scroll_into_view_if_needed()
        steps_scroller = steps_plot.locator('xpath=ancestor::div[contains(@class,"scrollable-chart")][1]')
        sbox = steps_scroller.bounding_box()
        _cdp_touch_swipe(
            page,
            sbox['x'] + sbox['width'] * 0.8,
            sbox['y'] + sbox['height'] / 2,
            sbox['x'] + sbox['width'] * 0.15,
            sbox['y'] + sbox['height'] / 2,
        )
        page.wait_for_function(
            "() => document.getElementById('plot-overview-steps').closest('.scrollable-chart').scrollLeft > 10"
        )

        # Touch lock survives period switching in Submission Activity and single tap opens drilldown.
        _select_mobile_section(page, 'staff-panel')
        _settled(page)
        period_btn = page.locator('#staff-panel [data-trend-year][aria-pressed="false"]').first
        period_btn.click()
        page.wait_for_function(
            """() => {
              const p = document.getElementById('plot-submitted-by-date-activity');
              return p.dataset.touchScrollLocked === 'true'
                && p._fullLayout.dragmode === false
                && p._fullLayout.xaxis.fixedrange === true;
            }"""
        )

        # Single tap on Staff bar opens drilldown and keeps it open (no double-fire toggle-close).
        bar = page.locator('#plot-submitted-by-workload .bars .point path').first
        bar.scroll_into_view_if_needed()
        bar_box = bar.bounding_box()
        page.touchscreen.tap(bar_box['x'] + bar_box['width'] / 2, bar_box['y'] + bar_box['height'] / 2)
        expect(page.locator('#staff-volume-drilldown')).to_be_visible()
        page.wait_for_timeout(150)
        expect(page.locator('#staff-volume-drilldown')).to_be_visible()

        # Risk Overview: opt-in Zoom chart / Done zooming + Reset view + auto-relock.
        _select_mobile_section(page, 'risk-panel')
        _settled(page)
        toolbar = page.locator('#risk-zoom-toolbar')
        zoom_btn = page.locator('#toggle-risk-zoom')
        reset_btn = page.locator('#reset-risk-zoom')
        risk_plot = page.locator('#plot-age-idle-action-matrix')

        expect(toolbar).to_be_visible()
        expect(zoom_btn).to_have_attribute('aria-pressed', 'false')
        expect(zoom_btn).to_contain_text('Zoom chart')
        expect(reset_btn).to_be_hidden()

        # Category trace toggle keeps Risk plot touch-scroll-locked.
        page.locator('.action-matrix-card .chart-category-list button').first.click()
        page.wait_for_function(
            "() => document.getElementById('plot-age-idle-action-matrix')._fullLayout.dragmode === false"
        )

        initial_ranges = risk_plot.evaluate(
            'p => ({ x: p._fullLayout.xaxis.range.slice(), y: p._fullLayout.yaxis.range.slice() })'
        )
        zoom_btn.click()
        expect(zoom_btn).to_have_attribute('aria-pressed', 'true')
        expect(zoom_btn).to_contain_text('Done zooming')
        expect(reset_btn).to_be_visible()
        page.wait_for_function(
            """() => {
              const p = document.getElementById('plot-age-idle-action-matrix');
              return p._fullLayout.dragmode === 'zoom'
                && p._fullLayout.xaxis.fixedrange === false
                && p._fullLayout.yaxis.fixedrange === false;
            }"""
        )

        # Simulate zooming in, then reset view restores initial bounds.
        risk_plot.evaluate(
            "p => Plotly.relayout(p, { 'xaxis.range': [1, 3], 'yaxis.range': [0.5, 2] })"
        )
        reset_btn.click()
        page.wait_for_function(
            """init => {
              const p = document.getElementById('plot-age-idle-action-matrix');
              return Math.abs(p._fullLayout.xaxis.range[0] - init.x[0]) < 1e-4
                && Math.abs(p._fullLayout.xaxis.range[1] - init.x[1]) < 1e-4;
            }""",
            arg=initial_ranges,
        )

        # Switching away from Risk Overview auto-re-locks zoom.
        _select_mobile_section(page, 'overview-panel')
        expect(zoom_btn).to_have_attribute('aria-pressed', 'false')
        assert risk_plot.evaluate('p => p.dataset.touchScrollLocked') == 'true'

        # Print hides Risk zoom toolbar.
        page.emulate_media(media='print')
        expect(toolbar).to_be_hidden()
        page.emulate_media(media='screen')
