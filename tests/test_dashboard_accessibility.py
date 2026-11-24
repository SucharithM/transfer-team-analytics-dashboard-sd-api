"""Data alternatives and keyboard visibility for offline reports."""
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
    assert focused.evaluate("e => getComputedStyle(e).outlineColor") == 'rgb(18, 87, 209)'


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
