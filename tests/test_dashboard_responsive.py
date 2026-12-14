"""Mobile navigation and overview behavior."""
from playwright.sync_api import expect
from .test_dashboard_pdf import _open, _report, browser, page  # noqa: F401


def test_mobile_navigation_and_supporting_metrics(page, tmp_path):
    page.set_viewport_size({'width': 320, 'height': 900})
    _open(page, _report(tmp_path / 'mobile.html', 'stress'))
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


def test_escape_dismisses_tooltip_before_mobile_menu(page, tmp_path):
    page.set_viewport_size({'width': 390, 'height': 900})
    _open(page, _report(tmp_path / 'escape.html'))
    toggle = page.locator('#toggle-report-navigation')
    toggle.click()
    page.locator('#save-pdf').focus()
    expect(page.locator('#pdf-export-hint')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#pdf-export-hint')).to_be_hidden()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    page.keyboard.press('Escape')
    expect(toggle).to_have_attribute('aria-expanded', 'false')
