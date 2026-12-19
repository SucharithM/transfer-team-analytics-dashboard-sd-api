"""Browser checks are opt-in: DASHBOARD_PDF_BROWSER=chrome (or msedge)."""

import os
import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path

import pandas as pd
import pytest
from playwright.sync_api import expect, sync_playwright

from workflow_dashboard.analytics import build_analytics
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.dashboard_content import PAGE
from workflow_dashboard.dashboard_assets import (
    content_security_policy_for_markup as _content_security_policy,
)
from workflow_dashboard.dashboard_html import render_dashboard

from .test_analytics_cohorts import GENERATED_AT, sample_cases
from .test_outputs import _history_frames


def _report(path, scenario="sample"):
    cases = sample_cases()
    if scenario == "empty":
        cases = cases.iloc[:0]
    elif scenario == "stress":
        cases = pd.concat([cases.iloc[[0]]] * 120, ignore_index=True)
        cases["record_id"] = [f"synthetic-{i:03}" for i in range(len(cases))]
        cases["item_label"] = "Synthetic long label for a transcript evaluation case"
        cases["step_name"] = (
            "Transcript Evaluator - Pending Additional Synthetic Documentation"
        )
        cases["age_days"] = 30.0
        cases["idle_days"] = 8.0
        cases["submitted_at"] = GENERATED_AT - pd.Timedelta(days=30)
        cases["last_activity_at"] = GENERATED_AT - pd.Timedelta(days=8)
    analytics = build_analytics(
        cases, config=DashboardConfig(), generated_at=GENERATED_AT
    )
    history, owners = _history_frames(analytics)
    return render_dashboard(
        df=cases,
        analytics=analytics,
        history=history,
        owner_history=owners,
        output_path=path,
    )


def test_pdf_action_is_embedded_without_creating_a_pdf(tmp_path):
    markup = _report(tmp_path / "report.html").read_text(encoding="utf-8")
    assert PAGE.save_pdf in markup
    assert PAGE.save_pdf_hint in markup
    assert 'aria-describedby="pdf-export-hint"' in markup
    assert 'role="status" aria-live="polite"' in markup
    assert set(path.suffix for path in tmp_path.iterdir()) == {".html"}


@pytest.mark.parametrize(
    "end_tag",
    [
        "</script>",
        "</SCRIPT>",
        "</script >",
        "</script\t\n bar>",
        '</script foo="bar">',
        "</script/>",
    ],
)
def test_report_policy_hashes_browser_accepted_script_end_tags(end_tag):
    script = 'const value = "</scripture></script!>";\r\nconst next = 1;\r'
    markup = "<scripture>not a script</scripture><script>" + script + end_tag
    policy = _content_security_policy(markup)
    directives = {
        parts[0]: parts[1:]
        for directive in policy.split(";")
        if (parts := directive.split())
    }
    normalized = script.replace("\r\n", "\n").replace("\r", "\n")
    expected = (
        "'sha256-"
        + base64.b64encode(hashlib.sha256(normalized.encode()).digest()).decode()
        + "'"
    )
    assert directives["script-src"] == [expected]


def _script_hash(script: str) -> str:
    normalized = script.replace("\r\n", "\n").replace("\r", "\n")
    return (
        "'sha256-"
        + base64.b64encode(hashlib.sha256(normalized.encode("utf-8")).digest()).decode(
            "ascii"
        )
        + "'"
    )


def _parse_report_policy(markup: str) -> tuple[dict[str, list[str]], list[str]]:
    class ReportParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.policy = None
            self.scripts = []
            self.in_script = False

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy":
                self.policy = attrs["content"]
            if tag == "script":
                assert self.policy is not None
                assert "src" not in attrs
                self.scripts.append("")
                self.in_script = True

        def handle_data(self, data):
            if self.in_script:
                self.scripts[-1] += data

        def handle_endtag(self, tag):
            if tag == "script":
                self.in_script = False

    report = ReportParser()
    report.feed(markup)
    assert report.policy is not None
    directives = {
        parts[0]: parts[1:]
        for directive in report.policy.split(";")
        if (parts := directive.split())
    }
    return directives, report.scripts


def test_report_policy_authorizes_only_the_embedded_scripts(tmp_path):
    markup = _report(tmp_path / "report.html").read_text(encoding="utf-8")
    assert markup.count('http-equiv="Content-Security-Policy"') == 1
    directives, scripts = _parse_report_policy(markup)
    expected = {_script_hash(script) for script in scripts}
    policy_hashes = directives["script-src"]
    assert len(policy_hashes) == len(set(policy_hashes))
    assert len(policy_hashes) == len(expected)
    assert set(policy_hashes) == expected
    for name in ("default-src", "object-src", "base-uri", "form-action"):
        assert directives[name] == ["'none'"]


def test_content_security_policy_deduplicates_hashes_in_deterministic_order():
    from workflow_dashboard.dashboard_assets import content_security_policy

    first = "const a = 1;\r\n"
    first_lf = "const a = 1;\n"
    second = "const b = 2;\r"
    policy = content_security_policy([first, second, first_lf, second])
    directives = {
        parts[0]: parts[1:]
        for directive in policy.split(";")
        if (parts := directive.split())
    }
    assert directives["script-src"] == [_script_hash(first), _script_hash(second)]


def test_report_policy_blocks_added_scripts_and_connections(
    page, tmp_path, monkeypatch
):
    from workflow_dashboard import dashboard_sections

    table_html = dashboard_sections.observation_table_html
    monkeypatch.setattr(
        dashboard_sections,
        "observation_table_html",
        lambda *args, **kwargs: table_html(*args, **kwargs)
        + "<script>window.renderInjectionRan = true;</script>",
    )
    page.add_init_script("""window.cspViolations = [];
        document.addEventListener('securitypolicyviolation', event => {
          window.cspViolations.push(event.effectiveDirective);
        });""")
    path = _report(tmp_path / "report.html")
    markup = path.read_text(encoding="utf-8")
    path.write_text(
        markup.replace(
            "</body>", "<script>window.injectedScriptRan = true;</script></body>"
        ),
        encoding="utf-8",
    )
    _open(page, path)
    page.wait_for_function("() => window.cspViolations.includes('script-src-elem')")
    assert page.evaluate("window.injectedScriptRan === undefined")
    assert page.evaluate("window.renderInjectionRan === undefined")
    page.evaluate("fetch('https://blocked.example.test/records').catch(() => {})")
    page.wait_for_function("() => window.cspViolations.includes('connect-src')")


@pytest.fixture
def browser():
    channel = os.environ.get("DASHBOARD_PDF_BROWSER")
    if not channel:
        pytest.skip(
            "Set DASHBOARD_PDF_BROWSER=chrome or msedge to run real browser checks"
        )
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(channel=channel, ignore_default_args=["--hide-scrollbars"])
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(
        viewport={"width": 1440, "height": 1000}, offline=True
    )
    value = context.new_page()
    errors = []
    value.on("pageerror", lambda error: errors.append(str(error)))
    value.add_init_script(
        "window.printCalls = 0; window.print = () => { window.printCalls++; };"
    )
    yield value
    assert not errors
    context.close()


def _open(page, path):
    page.goto(path.resolve().as_uri())
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('.chart-container .js-plotly-plot')).every(p => p.dataset.pdfReady === 'true')"
    )
    page.wait_for_function("() => document.body.classList.contains('tabs-ready')")


def _open_navigation(page):
    toggle = page.locator('#toggle-report-navigation')
    if toggle.is_visible() and toggle.get_attribute('aria-expanded') == 'false':
        toggle.click()


def _select_tab(page, target):
    page.wait_for_function("() => document.getElementById('toggle-report-navigation').hidden === !matchMedia('(max-width: 900px)').matches")
    link = page.locator('#tab-' + target)
    if not link.is_visible():
        _open_navigation(page)
    link.click()


def _show_metrics(page):
    toggle = page.locator('#toggle-supporting-metrics')
    if toggle.is_visible() and toggle.get_attribute('aria-expanded') == 'false':
        toggle.click()


def test_report_omits_cloud_sharing_button(page, tmp_path):
    _open(page, _report(tmp_path / "report.html"))
    assert page.locator(".modebar-btn").count() > 0
    assert page.locator('[data-title="Share chart..."]').count() == 0


def _prepare(page):
    _open_navigation(page)
    before = page.evaluate("window.printCalls")
    page.locator("#save-pdf").click()
    page.wait_for_function("count => window.printCalls === count", arg=before + 1)
    assert page.locator("#save-pdf").is_disabled()
    assert (
        page.locator(".pdf-chart").count()
        == page.locator(".chart-container .js-plotly-plot").count()
    )
    for image in page.locator(".pdf-chart").all():
        assert image.get_attribute("alt") == image.evaluate(
            'image => image.closest(".chart-container").getAttribute("aria-label")'
        )
    for title in (
        "Current open cases",
        "Progress and aging of open cases",
        "Open cases by age and activity",
    ):
        assert page.locator(f'.pdf-chart[alt="{title}"]').count() == 1


@pytest.mark.parametrize("width", [1440, 1024, 720, 390])
def test_header_layout_and_tooltip(page, tmp_path, width):
    page.set_viewport_size({"width": width, "height": 1000})
    _open(page, _report(tmp_path / "report.html"))
    _open_navigation(page)
    button = page.get_by_role("button", name=PAGE.save_pdf)
    hint = page.locator("#pdf-export-hint")
    expect(hint).to_be_hidden()
    header_height = page.locator(".dashboard-header").bounding_box()["height"]
    assert page.locator(".dashboard-header").evaluate("""header => {
      const title = header.querySelector('h1').getBoundingClientRect();
      const intro = header.querySelector('.header-intro').getBoundingClientRect();
      return intro.top >= title.bottom && title.width > 0;
    }""")
    expect(page.locator(".dashboard-header .header-top")).to_be_hidden()
    assert page.locator(".dashboard-header .generated-at").count() == 0
    for selector in ("h1", ".header-intro"):
        bounds = page.locator(f".dashboard-header {selector}").bounding_box()
        assert bounds["x"] >= 0
        assert bounds["x"] + bounds["width"] <= width
    expect(page.locator('.dashboard-sidebar #save-pdf')).to_be_visible()
    assert page.locator(".dashboard-header").evaluate(
        "header => header.scrollWidth <= header.clientWidth"
    )
    assert page.locator(".report-about p").all_text_contents() == list(
        PAGE.intro_paragraphs
    )
    button.hover()
    expect(hint).to_be_visible()
    hint.hover()
    expect(hint).to_be_visible()
    assert page.locator(".dashboard-header").bounding_box()["height"] == header_height
    assert hint.bounding_box()["x"] >= 0
    assert hint.bounding_box()["x"] + hint.bounding_box()["width"] <= width
    page.mouse.move(0, 0)
    expect(hint).to_be_hidden()
    button.focus()
    expect(hint).to_be_visible()
    button.press("Escape")
    expect(hint).to_be_hidden()
    page.locator(".info-button").first.focus()
    button.focus()
    expect(hint).to_be_visible()
    artifact_dir = os.environ.get("DASHBOARD_PDF_ARTIFACT_DIR")
    if artifact_dir:
        page.mouse.move(0, 0)
        button.evaluate("button => button.blur()")
        page.locator(".dashboard-header").screenshot(
            path=str(Path(artifact_dir) / f"header-{width}.png")
        )


def test_keyboard_loading_feedback_and_print_restore(page, tmp_path):
    _open(page, _report(tmp_path / "report.html"))
    button = page.locator("#save-pdf")
    width = button.bounding_box()["width"]
    # Hold preparation until the loading state can be inspected deterministically.
    page.evaluate("""() => {
      const original = Plotly.toImage;
      Plotly.toImage = async (...args) => {
        await new Promise(resolve => { window.releasePdfPreparation = resolve; });
        Plotly.toImage = original;
        return original(...args);
      };
    }""")
    button.focus()
    button.press("Enter")
    expect(button).to_be_disabled()
    expect(button).to_have_attribute("aria-busy", "true")
    expect(button).to_have_text(PAGE.preparing_pdf)
    expect(page.locator(".pdf-spinner")).to_be_visible()
    expect(page.locator(".pdf-printer-icon")).to_be_hidden()
    expect(page.locator("#pdf-export-hint")).to_be_hidden()
    assert button.bounding_box()["width"] == width
    assert page.evaluate("window.printCalls") == 0
    page.emulate_media(reduced_motion="reduce")
    assert (
        page.locator(".pdf-spinner").evaluate(
            "spinner => getComputedStyle(spinner).animationName"
        )
        == "none"
    )
    page.wait_for_function("() => typeof window.releasePdfPreparation === 'function'")
    page.evaluate("window.releasePdfPreparation()")
    page.wait_for_function("() => window.printCalls === 1")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(button).to_be_enabled()
    expect(button).to_have_text(PAGE.save_pdf)
    expect(button).to_be_focused()
    expect(page.locator(".pdf-spinner")).to_be_hidden()
    expect(page.locator(".pdf-printer-icon")).to_be_visible()
    assert not button.get_attribute("aria-busy")
    button.press("Space")
    page.wait_for_function("() => window.printCalls === 2")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(button).to_have_text(PAGE.save_pdf)
    page.emulate_media(media="print")
    expect(page.locator(".pdf-export")).to_be_hidden()


def test_touch_action_target(browser, tmp_path):
    with browser.new_context(
        has_touch=True, is_mobile=True, viewport={"width": 390, "height": 900}
    ) as context:
        touch_page = context.new_page()
        _open(touch_page, _report(tmp_path / "touch-report.html"))
        _open_navigation(touch_page)
        assert touch_page.locator("#save-pdf").bounding_box()["height"] >= 44


@pytest.mark.parametrize("scenario", ["sample", "empty", "stress"])
def test_offline_pdf_layout_and_restore(page, tmp_path, scenario):
    artifact_dir = Path(os.environ.get("DASHBOARD_PDF_ARTIFACT_DIR", str(tmp_path)))
    artifact_dir.mkdir(parents=True, exist_ok=True)
    _open(page, _report(artifact_dir / f"{scenario}.html", scenario))
    _select_tab(page, "risk-panel")
    if scenario != "empty":
        page.locator("[data-action-bucket]:not([disabled])").first.click()
        selected = page.locator("#age-idle-action-rows").inner_text()
        assert selected
    _prepare(page)
    page.emulate_media(media="print")
    assert page.locator('#overview-panel > .dashboard-section').evaluate(
        'e => getComputedStyle(e).breakBefore') == 'auto'
    # Exercise landscape's actual printable width, including formerly scrolling tables.
    page.set_viewport_size({"width": 980, "height": 740})
    assert page.locator('.kpi-grid').evaluate(
        'e => getComputedStyle(e).gridTemplateColumns.split(" ").length') == 4
    assert page.locator("#save-pdf").is_hidden()
    expect(page.locator("#close-workflow-guide")).to_be_hidden()
    expect(page.locator(".legend-item:visible")).to_have_count(6)
    assert page.locator(".js-plotly-plot").first.is_hidden()
    assert page.locator("#operations-panel .pdf-chart").first.is_visible()
    expect(page.locator(".overview-charts")).to_be_hidden()
    expect(page.locator(".print-credit")).to_be_visible()
    assert page.evaluate(
        """() => Array.from(document.querySelectorAll('.data-table')).every(
        t => t.scrollWidth <= t.clientWidth + 1)"""
    )
    if scenario == "stress":
        assert page.locator("#problem-rows-table tbody tr").count() == 120
        assert page.locator("#age-idle-action-rows tr").count() == 120
    if scenario != "empty":
        assert (
            page.locator(".risk-chart-frame").evaluate(
                "e => getComputedStyle(e).display"
            )
            == "inline-block"
        )
        assert page.locator(".risk-chart-frame").bounding_box()["height"] < 600
    pdf = page.pdf(
        path=str(artifact_dir / f"{scenario}.pdf"),
        prefer_css_page_size=True,
        print_background=True,
    )
    assert pdf.startswith(b"%PDF")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    page.emulate_media(media="screen")
    assert page.locator("#save-pdf").is_enabled()
    expect(page.locator("#workflow-guide")).to_be_hidden()
    expect(page.locator("#save-pdf")).to_have_text(PAGE.save_pdf)
    expect(page.locator("#pdf-export-status")).to_be_empty()
    expect(page.locator(".pdf-spinner")).to_be_hidden()
    assert page.locator(".pdf-chart").count() == 0
    assert page.locator("#plot-age-idle-action-matrix").is_visible()
    assert page.locator("#risk-panel").is_visible()
    assert page.locator("#case-metrics-panel").is_hidden()
    if scenario != "empty":
        assert page.locator("#age-idle-action-rows").inner_text() == selected
        page.locator("#age-idle-action-clear").click()
        assert page.locator("#age-idle-action-drilldown").is_hidden()
    _prepare(page)
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    assert page.locator("#save-pdf").is_enabled()


def test_preparation_failure_and_duplicate_clicks(page, tmp_path):
    _open(page, _report(tmp_path / "report.html"))
    page.evaluate("""() => {
      const original = Plotly.toImage;
      let attempts = 0;
      Plotly.toImage = (...args) => ++attempts === 2
        ? Promise.reject(new Error('synthetic failure')) : original(...args);
    }""")
    page.locator("#save-pdf").click()
    page.wait_for_function(
        "() => document.getElementById('pdf-export-status').textContent.includes('Please try again')"
    )
    assert page.evaluate("window.printCalls") == 0
    assert page.locator("#save-pdf").is_enabled()
    expect(page.locator("#save-pdf")).to_have_text(PAGE.save_pdf)
    expect(page.locator("#pdf-export-status")).to_have_text(PAGE.pdf_error)
    expect(page.locator("#save-pdf")).to_be_focused()
    expect(page.locator(".pdf-spinner")).to_be_hidden()
    assert page.locator(".pdf-chart").count() == 0
    # Two events in the same turn simulate a fast duplicate action, even bypassing disabled UI.
    page.evaluate("""() => {
      const button = document.getElementById('save-pdf');
      button.dispatchEvent(new Event('click'));
      button.dispatchEvent(new Event('click'));
    }""")
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator(".pdf-chart").count() == 14
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    assert page.locator("#save-pdf").is_enabled()
    expect(page.locator("#pdf-export-status")).to_be_empty()


def test_registered_script_policy_excludes_injected_table_script_statically(
    tmp_path, monkeypatch
):
    import html as html_lib
    from workflow_dashboard import dashboard_sections

    injected_body = "window.renderInjectionStatic = true;"
    table_html = dashboard_sections.observation_table_html
    monkeypatch.setattr(
        dashboard_sections,
        "observation_table_html",
        lambda *args, **kwargs: table_html(*args, **kwargs) + f"<script>{injected_body}</script>",
    )
    markup = _report(tmp_path / "static-csp.html").read_text(encoding="utf-8")
    directives, scripts = _parse_report_policy(markup)
    assert injected_body in scripts
    injected_hash = _script_hash(injected_body)
    authorized = set(directives["script-src"])
    legitimate_hashes = {_script_hash(script) for script in scripts if script != injected_body}
    assert authorized == legitimate_hashes
    assert injected_hash not in authorized

    # Confirm our decoded policy check detects the hash when HTML-escaped in a meta tag.
    permissive_policy = html_lib.escape(
        _content_security_policy(f"<script>{injected_body}</script>"),
        quote=True,
    )
    permissive_directives, _ = _parse_report_policy(
        f'<meta http-equiv="Content-Security-Policy" content="{permissive_policy}">'
        f"<script>{injected_body}</script>"
    )
    assert injected_hash in permissive_directives["script-src"]


def test_print_waits_for_pending_prepare_promises_and_restores_screen_state(
    page, tmp_path
):
    _open(page, _report(tmp_path / "print-pending.html", "stress"))
    _select_tab(page, "exceptions-panel")
    search = page.get_by_label("Search", exact=True)
    search.fill("synthetic-00")
    filtered_count = page.locator(".observation-table tbody tr:visible").count()
    assert 0 < filtered_count < 120

    page.evaluate("""() => {
      document.addEventListener('dashboard-prepare-print', event => {
        event.detail.pending.push(new Promise(resolve => {
          window.releasePendingChartUpdate = resolve;
        }));
      });
    }""")
    page.locator("#save-pdf").click()
    page.wait_for_function("() => typeof window.releasePendingChartUpdate === 'function'")
    assert page.evaluate("window.printCalls") == 0
    expect(page.locator("#save-pdf")).to_have_attribute("aria-busy", "true")

    page.evaluate("window.releasePendingChartUpdate()")
    page.wait_for_function("() => window.printCalls === 1")
    page.emulate_media(media="print")
    assert page.locator(".observation-table tbody tr:visible").count() == 120
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    page.emulate_media(media="screen")

    expect(page.locator("#exceptions-panel")).to_be_visible()
    expect(search).to_have_value("synthetic-00")
    assert page.locator(".observation-table tbody tr:visible").count() == filtered_count
    assert page.locator(".pdf-chart").count() == 0
    assert not page.locator("#save-pdf").get_attribute("aria-busy")
    assert not page.evaluate("document.body.classList.contains('pdf-prepared')")
