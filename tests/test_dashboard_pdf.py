"""Browser checks are opt-in: DASHBOARD_PDF_BROWSER=chrome (or msedge)."""

import base64
import hashlib
import html
from html.parser import HTMLParser
import os
from pathlib import Path
import re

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


def _report(path, scenario="sample", *, config=None):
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
        cases, config=config or DashboardConfig(), generated_at=GENERATED_AT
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


def _open_raw(page, path, *, fragment=""):
    """Navigate without waiting for chart readiness or tab initialization."""
    page.goto(path.resolve().as_uri() + fragment)


from .browser_probes import install_browser_probes as _install_browser_probes


def _open(page, path):
    page.goto(path.resolve().as_uri())
    page.wait_for_function(
        """() => {
          const expected = Array.from(document.querySelectorAll('.chart-container .plotly-graph-div'));
          return expected.length > 0 && expected.every(
            p => p.classList.contains('js-plotly-plot') && p.dataset.pdfReady === 'true'
          );
        }"""
    )
    page.wait_for_function("() => document.body.classList.contains('tabs-ready')")


def _open_navigation(page):
    page.wait_for_function(
        "() => document.getElementById('toggle-report-navigation').hidden === !matchMedia('(max-width: 900px)').matches"
    )
    toggle = page.locator('#toggle-report-navigation')
    if toggle.is_visible() and toggle.get_attribute('aria-expanded') == 'false':
        toggle.click()


def _select_tab(page, target):
    page.wait_for_function("() => document.getElementById('toggle-report-navigation').hidden === !matchMedia('(max-width: 900px)').matches")
    link = page.locator('#tab-' + target)
    if not link.is_visible():
        _open_navigation(page)
    link.click()


def _settled(page):
    page.wait_for_function("""() => {
      const shell = document.querySelector('.dashboard-tabs');
      return !shell.style.minHeight && Array.from(document.querySelectorAll('.tab-panels'))
        .every(host => !host.style.height) && [...document.querySelectorAll('.js-plotly-plot')]
        .filter(plot => plot.getClientRects().length)
        .every(plot => Math.abs(plot._fullLayout.width - plot.clientWidth) < 2);
    }""")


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


def test_custom_labels_wrap_and_print_offline(page, tmp_path):
    config = DashboardConfig(
        university_name="Lakeside University of Arts & Applied Sciences",
        office_name="Office of Admissions & Academic Records",
        team_name="InternationalCredentialEvaluationServices",
        dashboard_title="InternationalCredentialEvaluationServices <Overview>",
    )
    _open(page, _report(tmp_path / "custom.html", config=config))
    expect(page).to_have_title(config.dashboard_title)
    expect(page.locator("h1")).to_have_text(config.dashboard_title)
    expect(page.locator(".university-name")).to_have_text(config.university_name)
    for width in (1440, 901, 390):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.locator(".university-masthead, .dashboard-header").evaluate_all(
            "els => els.every(el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight)"
        )
    _open_navigation(page)
    page.locator("#show-workflow-guide").click()
    guide = page.locator("#workflow-guide")
    expect(guide).to_be_visible()
    assert guide.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.keyboard.press("Escape")
    _prepare(page)
    page.emulate_media(media="print")
    expect(page.locator(".header-top .eyebrow")).to_be_visible()
    expect(page.locator(".header-top .eyebrow")).to_have_text(config.team_name)
    expect(page.locator(".report-about-meta")).to_have_text(f"{config.office_name} · {config.team_name}")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")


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
    defaults = DashboardConfig()
    expect(page.locator(".university-name")).to_have_text(defaults.university_name)
    expect(page.locator(".university-team")).to_have_text(f"{defaults.office_name} · {defaults.team_name}")
    assert page.locator(".report-about p").all_text_contents() == [
        paragraph.format(office_name=defaults.office_name) for paragraph in PAGE.intro_paragraphs
    ]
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


def test_browser_probes_control_run_records_all_expected_plots_and_controlled_clock(
    page, tmp_path
):
    from workflow_dashboard.charts.embed import FIGURE_ORDER, plot_div_id

    _install_browser_probes(page, clock=True)
    _open(page, _report(tmp_path / "probe-control.html"))

    expected_ids = [plot_div_id(key) for key in FIGURE_ORDER]
    new_plot_ids = page.evaluate(
        "() => window.__dashboardProbe.plotly.calls.filter(c => c.op === 'newPlot').map(c => c.plotId)"
    )
    assert len(new_plot_ids) == len(expected_ids)
    assert set(new_plot_ids) == set(expected_ids)
    assert new_plot_ids[0] == expected_ids[0]

    # Controlled clock fires a 30s timer immediately on advance without wall-clock sleep.
    fired = page.evaluate(
        """() => {
          let triggered = false;
          window.setTimeout(() => { triggered = true; }, 30000);
          window.__dashboardProbe.clock.advance(29999);
          const before = triggered;
          window.__dashboardProbe.clock.advance(1);
          return { before, after: triggered };
        }"""
    )
    assert fired == {"before": False, "after": True}

    # Print spy records preparation state and isolates synchronous throw mode.
    _prepare(page)
    spy_calls = page.evaluate("() => window.__dashboardProbe.print.calls")
    assert len(spy_calls) == 1
    assert spy_calls[0]["pdfPrepared"] is True
    assert spy_calls[0]["pdfChartCount"] == len(expected_ids)
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")

    threw = page.evaluate(
        """() => {
          window.__dashboardProbe.print.setMode('throw', 'probe throw');
          try {
            window.print();
            return null;
          } catch (err) {
            return err.message;
          } finally {
            window.__dashboardProbe.print.setMode('pass');
          }
        }"""
    )
    assert threw == "probe throw"


def test_print_refuses_inconsistent_chart_and_exports_matching_period_after_retry(
    page, tmp_path
):
    from .test_submission_activity import _render_report as _render_staff_report

    _, path = _render_staff_report(tmp_path)
    _install_browser_probes(page)
    _open(page, path)
    _select_tab(page, "staff-panel")

    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    # Force partial mutation (30-day figure) + failed rollback so plot data != 2026 caption.
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'reject', afterCall: true, message: 'update fail' });
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'rollback fail' });
        }"""
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('[aria-label=\"Period for Cases submitted by staff and date\"]').getAttribute('aria-busy') === null"
    )

    # Save PDF must refuse to print an inconsistent plot (0 dialog calls, actionable error, controls restored).
    page.locator("#save-pdf").click()
    expect(page.locator("#pdf-export-status")).to_have_text(PAGE.pdf_error)
    assert page.evaluate("window.printCalls") == 0
    assert page.locator(".pdf-chart").count() == 0
    expect(page.locator("#save-pdf")).to_be_enabled()
    expect(page.locator("#save-pdf")).to_be_focused()

    # Valid retry aligns the figure, summary, button, and export image on Last 30 days.
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    expect(group.get_by_role("button", name="Last 30 days", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 1")
    captures = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity')"
    )
    assert len(captures) == 1
    assert captures[0]["xLength"] == 30
    assert captures[0]["selectedPeriod"] == "recent_30d"
    assert "Peak Dec 2026" not in captures[0]["summaryText"]
    print_call = page.evaluate("() => window.__dashboardProbe.print.calls[0]")
    assert print_call["pressed"]["plot-submitted-by-date-activity"] == "recent_30d"
    assert "Peak Dec 2026" not in print_call["summaries"]["plot-submitted-by-date-activity"]
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator("#save-pdf")).to_be_enabled()


@pytest.mark.parametrize("stalled_stage", ["pending", "toImage", "decode"])
def test_print_preparation_enforces_single_deadline_across_stalled_stages(
    page, tmp_path, stalled_stage
):
    _install_browser_probes(page, clock=True)
    _open(page, _report(tmp_path / f"stall-{stalled_stage}.html"))

    if stalled_stage == "pending":
        page.evaluate(
            """() => {
              document.addEventListener('dashboard-prepare-print', event => {
                if (window.__stallOnce) return;
                window.__stallOnce = true;
                event.detail.pending.push(new Promise(resolve => { window.__releaseLatePending = resolve; }));
              });
            }"""
        )
    elif stalled_stage == "toImage":
        # Stall on the 3rd plot so 2 images are already built when the deadline expires.
        page.evaluate(
            """() => {
              window.__dashboardProbe.plotly.setRule('toImage', 'plot-in-the-works-by-step', { mode: 'holdBefore' });
            }"""
        )
    elif stalled_stage == "decode":
        page.evaluate(
            "() => window.__dashboardProbe.imageDecode.setRule({ mode: 'hold', once: true })"
        )

    page.locator("#save-pdf").click()
    if stalled_stage == "toImage":
        page.wait_for_function(
            "() => window.__dashboardProbe.plotly.pending('toImage', 'plot-in-the-works-by-step').length === 1"
        )
        assert page.locator(".pdf-chart").count() >= 1
    elif stalled_stage == "decode":
        page.wait_for_function("() => window.__dashboardProbe.imageDecode.hasPending()")
    else:
        page.wait_for_function("() => typeof window.__releaseLatePending === 'function'")

    # Advance past the single 30s preparation budget.
    page.evaluate("() => window.__dashboardProbe.clock.advance(30000)")
    expect(page.locator("#pdf-export-status")).to_have_text(PAGE.pdf_error)
    assert page.evaluate("() => window.printCalls") == 0
    assert page.locator(".pdf-chart").count() == 0
    expect(page.locator("#save-pdf")).to_be_enabled()
    expect(page.locator("#save-pdf")).to_be_focused()

    # Releasing the abandoned work AFTER timeout must NOT insert stray images or call print.
    if stalled_stage == "pending":
        page.evaluate("() => window.__releaseLatePending()")
    elif stalled_stage == "toImage":
        page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('toImage')")
    elif stalled_stage == "decode":
        page.evaluate("() => window.__dashboardProbe.imageDecode.release()")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.evaluate("() => window.printCalls") == 0
    assert page.locator(".pdf-chart").count() == 0

    # Clean retry succeeds.
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator(".pdf-chart").count() == 14
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator("#save-pdf")).to_be_enabled()


def test_print_isolates_late_rejection_thrown_print_and_long_open_dialog(page, tmp_path):
    _install_browser_probes(page, clock=True)
    _open(page, _report(tmp_path / "print-isolation.html"))

    # 1. Timeout on stalled toImage, start retry, then late-reject old toImage during retry.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('toImage', 'plot-overview-steps', { mode: 'holdBefore' })"
    )
    page.locator("#save-pdf").click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('toImage', 'plot-overview-steps').length === 1"
    )
    old_token = page.evaluate(
        "() => window.__dashboardProbe.plotly.pending('toImage', 'plot-overview-steps')[0].id"
    )
    page.evaluate("() => window.__dashboardProbe.clock.advance(30000)")
    expect(page.locator("#pdf-export-status")).to_have_text(PAGE.pdf_error)

    # Hold retry on second plot so we can reject the old abandoned attempt while retry is active.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('toImage', 'plot-overview-completions', { mode: 'holdBefore' })"
    )
    page.locator("#save-pdf").click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('toImage', 'plot-overview-completions').length === 1"
    )
    page.evaluate("id => window.__dashboardProbe.plotly.reject(id, 'late old failure')", old_token)
    page.evaluate("() => new Promise(r => requestAnimationFrame(r))")
    # Active retry must remain locked and unaffected by the old rejection.
    expect(page.locator("#save-pdf")).to_be_disabled()
    page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('toImage', 'plot-overview-completions')")
    page.wait_for_function("() => window.printCalls === 1")

    # 2. Dialog staying open beyond 30s preparation budget must NOT trigger timeout or tear down print DOM.
    page.evaluate("() => window.__dashboardProbe.clock.advance(60000)")
    assert page.evaluate("() => document.body.classList.contains('pdf-prepared')") is True
    assert page.locator(".pdf-chart").count() == 14
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator("#save-pdf")).to_be_enabled()

    # 3. Thrown window.print() restores screen state cleanly and allows retry.
    page.evaluate("() => window.__dashboardProbe.print.setMode('throw', 'print dialog blocked')")
    page.locator("#save-pdf").click()
    expect(page.locator("#pdf-export-status")).to_have_text(PAGE.pdf_error)
    assert page.locator(".pdf-chart").count() == 0
    assert page.evaluate("() => document.body.classList.contains('pdf-prepared')") is False
    expect(page.locator("#save-pdf")).to_be_enabled()

    page.evaluate("() => window.__dashboardProbe.print.setMode('pass')")
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 2")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator("#save-pdf")).to_be_enabled()


def test_print_coordinates_pending_legend_toggles_and_simultaneous_period_changes(
    page, tmp_path
):
    from .test_submission_activity import _render_report as _render_staff_report

    _, path = _render_staff_report(tmp_path)
    _install_browser_probes(page, clock=True)
    _open(page, path)

    # Open a Risk drilldown so we verify drilldown state survives print coordination.
    _select_tab(page, "risk-panel")
    page.locator("[data-action-bucket]:not([disabled])").first.click()
    expect(page.locator("#age-idle-action-drilldown")).to_be_visible()

    # Hold a legend toggle on Risk AND start Save PDF: print must wait and disable legend controls during capture.
    legend_button = page.locator(".action-matrix-card .chart-category-list button").first
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'holdBefore' })"
    )
    legend_button.click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('restyle', 'plot-age-idle-action-matrix').length === 1"
    )

    page.locator("#save-pdf").click()
    expect(legend_button).to_be_disabled()
    # Wait long enough that uncoordinated print would capture images before restyle settles.
    page.evaluate("() => new Promise(r => setTimeout(r, 400))")
    assert page.evaluate("() => window.printCalls") == 0
    assert page.evaluate("() => window.__dashboardProbe.plotly.imageCaptures.length") == 0

    # Release legend toggle -> print captures updated visibility ('legendonly') matching aria-pressed='false'.
    page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('restyle', 'plot-age-idle-action-matrix')")
    page.wait_for_function("() => window.printCalls === 1")
    risk_capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-age-idle-action-matrix').pop()"
    )
    assert risk_capture["visibleTraces"][0] == "legendonly"
    expect(legend_button).to_have_attribute("aria-pressed", "false")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(legend_button).to_be_enabled()
    expect(page.locator("#age-idle-action-drilldown")).to_be_visible()

    # Simultaneous period update failure + valid legend toggle: period failure leaves legend toggle intact.
    _select_tab(page, "staff-panel")
    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'holdBefore' });
          window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'holdBefore' });
        }"""
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.evaluate("() => document.querySelector('.action-matrix-card .chart-category-list button').click()")
    page.wait_for_function(
        """() => window.__dashboardProbe.plotly.pending('react', 'plot-submitted-by-date-activity').length === 1 &&
          window.__dashboardProbe.plotly.pending('restyle', 'plot-age-idle-action-matrix').length === 1"""
    )
    page.locator("#save-pdf").click()
    # Reject the period update (which rolls back cleanly to 2026) and succeed the legend toggle (back to visible).
    page.evaluate("() => window.__dashboardProbe.plotly.rejectMatching('react', 'plot-submitted-by-date-activity', 'period fail')")
    page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('restyle', 'plot-age-idle-action-matrix')")
    page.wait_for_function("() => window.printCalls === 2")
    assert page.evaluate("() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === true") is True
    expect(legend_button).to_have_attribute("aria-pressed", "true")
    expect(group.get_by_role("button", name="2026", exact=True)).to_have_attribute("aria-pressed", "true")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator("#save-pdf")).to_be_enabled()


def _same_month_multi_year_staff_report(tmp_path):
    """Build a Staff activity report with identical Nov/Dec columns in 2026 (6 cases) and 2025 (2 cases)."""
    generated_at = pd.Timestamp("2026-12-20T17:00:00Z")
    rows = [
        {"record_id": "y26-1", "owner": "Alex Smith", "submitted_at": pd.Timestamp("2026-11-05T14:00:00Z")},
        {"record_id": "y26-2", "owner": "Alex Smith", "submitted_at": pd.Timestamp("2026-11-12T14:00:00Z")},
        {"record_id": "y26-3", "owner": "Alex Smith", "submitted_at": pd.Timestamp("2026-11-18T14:00:00Z")},
        {"record_id": "y26-4", "owner": "Alex Smith", "submitted_at": pd.Timestamp("2026-12-03T14:00:00Z")},
        {"record_id": "y26-5", "owner": "Morgan Lee", "submitted_at": pd.Timestamp("2026-12-08T14:00:00Z")},
        {"record_id": "y26-6", "owner": "Morgan Lee", "submitted_at": pd.Timestamp("2026-12-14T14:00:00Z")},
        {"record_id": "y25-1", "owner": "Alex Smith", "submitted_at": pd.Timestamp("2025-11-10T14:00:00Z")},
        {"record_id": "y25-2", "owner": "Morgan Lee", "submitted_at": pd.Timestamp("2025-12-11T14:00:00Z")},
    ]
    records = pd.DataFrame(
        [
            {
                "record_id": r["record_id"],
                "item_label": f"No-Rule Transcript Evaluation | {r['record_id']} | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": r["owner"],
                "submitted_at": r["submitted_at"],
                "last_activity_at": generated_at - pd.Timedelta(days=2),
                "age_days": float((generated_at - r["submitted_at"]).days),
                "idle_days": 2.0,
            }
            for r in rows
        ]
    )
    analytics = build_analytics(records, config=DashboardConfig(), generated_at=generated_at)
    output = tmp_path / "same-month-staff.html"
    render_dashboard(
        df=records,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=output,
    )
    return output


def test_late_rollback_with_identical_month_labels_cannot_corrupt_live_chart_or_print(
    page, tmp_path
):
    path = _same_month_multi_year_staff_report(tmp_path)
    _install_browser_probes(page, clock=True, track_resize_listeners=True)
    _open(page, path)
    _select_tab(page, "staff-panel")

    baseline_listeners = page.evaluate("() => window.__dashboardProbe.resizeListeners.count()")
    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    summary = page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')
    expect(summary).to_contain_text("6 submissions")

    # 1. Select 2025: reject primary react AND hold rollback react past the 15s deadline.
    page.evaluate(
        """() => {
          window.__origStaffEl = document.getElementById('plot-submitted-by-date-activity');
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'update failed' });
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'holdBefore' });
        }"""
    )
    group.get_by_role("button", name="2025", exact=True).click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('react', 'plot-submitted-by-date-activity').length === 1"
    )
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        """() => document.querySelector('[aria-label="Period for Cases submitted by staff and date"]').getAttribute('aria-busy') === null &&
          document.getElementById('plot-submitted-by-date-activity').dataset.pdfReady === 'true'"""
    )
    assert page.evaluate("() => document.getElementById('plot-submitted-by-date-activity') !== window.__origStaffEl") is True
    assert page.evaluate("() => !window.__origStaffEl.isConnected") is True
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline_listeners

    # 2. Retry 2025 cleanly: heading, confirmedPeriod, accessible rows, and live heatmap agree on 2 submissions.
    group.get_by_role("button", name="2025", exact=True).click()
    expect(group.get_by_role("button", name="2025", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(summary).to_contain_text("2 submissions")

    # 3. Release the abandoned 2026 rollback BEFORE capture: live heatmap MUST stay on 2025 data.
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('react', 'plot-submitted-by-date-activity')") == 1
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    live_customdata = page.evaluate(
        "() => document.getElementById('plot-submitted-by-date-activity').data[0].customdata"
    )
    assert all("2025" in cell[1] for row in live_customdata for cell in row)
    assert sum(cell[2] for row in live_customdata for cell in row) == 2
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline_listeners

    # 4. Save PDF succeeds once and captures authentic 2025 heatmap values (2 submissions, Nov/Dec 2025).
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 1")
    capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity').pop()"
    )
    assert capture["selectedPeriod"] == "2025"
    assert "2 submissions" in capture["summaryText"]
    assert all("2025" in cell[1] for row in capture["firstTraceCustomdata"] for cell in row)
    assert sum(cell[2] for row in capture["firstTraceCustomdata"] for cell in row) == 2
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")

    # 5. Late rollback released DURING image generation also cannot corrupt the live plot or capture.
    group.get_by_role("button", name="2026", exact=True).click()
    expect(group.get_by_role("button", name="2026", exact=True)).to_have_attribute("aria-pressed", "true")
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'update failed 2' });
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'holdBefore' });
        }"""
    )
    group.get_by_role("button", name="2025", exact=True).click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('react', 'plot-submitted-by-date-activity').length === 1"
    )
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        "() => document.getElementById('plot-submitted-by-date-activity').dataset.pdfReady === 'true'"
    )
    group.get_by_role("button", name="2025", exact=True).click()
    expect(group.get_by_role("button", name="2025", exact=True)).to_have_attribute("aria-pressed", "true")
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('toImage', 'plot-overview-steps', { mode: 'holdBefore' })"
    )
    page.locator("#save-pdf").click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('toImage', 'plot-overview-steps').length === 1"
    )
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('react', 'plot-submitted-by-date-activity')") == 1
    page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('toImage', 'plot-overview-steps')")
    page.wait_for_function("() => window.printCalls === 2")
    capture2 = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity').pop()"
    )
    assert all("2025" in cell[1] for row in capture2["firstTraceCustomdata"] for cell in row)
    assert sum(cell[2] for row in capture2["firstTraceCustomdata"] for cell in row) == 2
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")

    # 6. Direct print-coherence guard: same Nov/Dec x-labels but 2026 z/customdata under 2025 heading MUST yield 0 print calls.
    page.evaluate(
        """() => {
          const plot = document.getElementById('plot-submitted-by-date-activity');
          const views = JSON.parse(document.getElementById('plot-submitted-by-date-activity-years').textContent);
          plot.data[0].z = views['2026'].data[0].z;
          plot.data[0].customdata = views['2026'].data[0].customdata;
        }"""
    )
    page.locator("#save-pdf").click()
    expect(page.locator("#pdf-export-status")).to_have_text(PAGE.pdf_error)
    assert page.evaluate("() => window.printCalls") == 2
    assert page.locator(".pdf-chart").count() == 0
    expect(page.locator("#save-pdf")).to_be_enabled()
    expect(page.locator("#save-pdf")).to_be_focused()

    # Clean retry switches back to coherent 2026 -> 2025 and prints exactly once more.
    group.get_by_role("button", name="2026", exact=True).click()
    group.get_by_role("button", name="2025", exact=True).click()
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 3")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")


def test_late_risk_legend_restyle_after_timeout_cannot_override_newer_toggles_or_print(
    page, tmp_path
):
    from .test_submission_activity import _render_report as _render_staff_report

    _, path = _render_staff_report(tmp_path)
    _install_browser_probes(page, clock=True, track_resize_listeners=True)
    _open(page, path)

    baseline_listeners = page.evaluate("() => window.__dashboardProbe.resizeListeners.count()")
    _select_tab(page, "risk-panel")
    page.locator("[data-action-bucket]:not([disabled])").first.click()
    expect(page.locator("#age-idle-action-drilldown")).to_be_visible()

    legend_button = page.locator(".action-matrix-card .chart-category-list button").first
    category_name = legend_button.locator(".category-name").inner_text()
    expect(legend_button).to_have_attribute("aria-pressed", "true")

    # 1. Hold initial hide restyle past the 15s timeout -> old Risk plot isolated and rebuilt visible.
    page.evaluate(
        """() => {
          window.__origRiskEl = document.getElementById('plot-age-idle-action-matrix');
          window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'holdBefore' });
        }"""
    )
    legend_button.click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('restyle', 'plot-age-idle-action-matrix').length === 1"
    )
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        """() => document.getElementById('plot-age-idle-action-matrix') !== window.__origRiskEl &&
          document.getElementById('plot-age-idle-action-matrix').dataset.pdfReady === 'true'"""
    )
    assert page.evaluate("() => !window.__origRiskEl.isConnected") is True
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline_listeners
    expect(legend_button).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#age-idle-action-drilldown")).to_be_visible()

    # 2. Toggle twice successfully (hide -> show, ending visible).
    legend_button.click()
    expect(legend_button).to_have_attribute("aria-pressed", "false")
    legend_button.click()
    expect(legend_button).to_have_attribute("aria-pressed", "true")

    # 3. Release old held hide restyle -> MUST NOT affect live Risk plot, button, accessible rows, or listeners.
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('restyle', 'plot-age-idle-action-matrix')") == 1
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    state = page.evaluate(
        """() => {
          const plot = document.getElementById('plot-age-idle-action-matrix');
          const drilldownRows = Array.from(document.querySelectorAll('#age-idle-action-rows tr'));
          return {
            dataVisible: plot.data[0].visible !== 'legendonly' && plot.data[0].visible !== false,
            fullVisible: plot._fullData[0].visible !== 'legendonly' && plot._fullData[0].visible !== false,
            drilldownRowsCount: drilldownRows.length,
            allDrilldownRowsVisible: drilldownRows.every(r => !r.hidden),
          };
        }"""
    )
    assert state["dataVisible"] is True
    assert state["fullVisible"] is True
    assert state["drilldownRowsCount"] > 0
    assert state["allDrilldownRowsVisible"] is True
    assert category_name != ""
    expect(legend_button).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline_listeners

    # 4. Risk plotly_click binding survived replacement onto the rebuilt node.
    clicked_id = page.evaluate(
        """() => {
          const plot = document.getElementById('plot-age-idle-action-matrix');
          const pkgId = plot.data[0].customdata[0][0];
          plot.emit('plotly_click', { points: [{ customdata: [pkgId] }] });
          return pkgId;
        }"""
    )
    expect(page.locator("#age-idle-action-drilldown-title")).to_have_text("Selected case")
    expect(page.locator("#age-idle-action-rows")).to_contain_text(clicked_id)

    # 5. Pending print + simultaneous independent year change on Staff activity with another timed-out Risk click.
    _select_tab(page, "staff-panel")
    staff_group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'holdBefore' });
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'holdBefore' });
        }"""
    )
    page.evaluate("() => document.querySelector('.action-matrix-card .chart-category-list button').click()")
    page.evaluate("() => document.querySelector('.action-matrix-card .chart-category-list button').click()")
    page.evaluate("() => document.querySelector('.action-matrix-card .chart-category-list button').click()")
    staff_group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        """() => window.__dashboardProbe.plotly.pending('restyle', 'plot-age-idle-action-matrix').length === 1 &&
          window.__dashboardProbe.plotly.pending('react', 'plot-submitted-by-date-activity').length === 1"""
    )
    page.locator("#save-pdf").click()
    page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('react', 'plot-submitted-by-date-activity')")
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function("() => window.printCalls === 1")
    risk_capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-age-idle-action-matrix').pop()"
    )
    staff_capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity').pop()"
    )
    assert risk_capture["visibleTraces"][0] == "legendonly"
    assert risk_capture["fullVisibleTraces"][0] == "legendonly"
    assert staff_capture["selectedPeriod"] == "recent_30d"
    expect(legend_button).to_have_attribute("aria-pressed", "false")
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    assert page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('restyle', 'plot-age-idle-action-matrix')") == 1
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline_listeners


@pytest.mark.parametrize(
    "fault_mode",
    ["empty_selector", "partial_dom", "duplicate_dom", "empty_inventory", "duplicate_inventory"],
)
def test_invalid_empty_partial_and_duplicate_plot_inventory_blocks_print_and_preserves_fallback(
    page, tmp_path, fault_mode
):
    report_path = _report(tmp_path / f"inventory-{fault_mode}.html")
    markup = report_path.read_text(encoding="utf-8")
    if fault_mode == "empty_inventory":
        markup = re.sub(
            r'(<script type="application/json" id="dashboard-plot-inventory">).*?(</script>)',
            r"\1[]\2",
            markup,
            count=1,
            flags=re.DOTALL,
        )
        new_csp = html.escape(_content_security_policy(markup), quote=True)
        markup = re.sub(
            r'(<meta http-equiv="Content-Security-Policy" content=")[^"]*(")',
            rf"\1{new_csp}\2",
            markup,
            count=1,
        )
        report_path.write_text(markup, encoding="utf-8")
    elif fault_mode == "duplicate_inventory":
        markup = re.sub(
            r'(<script type="application/json" id="dashboard-plot-inventory">)\[([^\]]+)\](</script>)',
            r'\1["plot-overview-steps","plot-overview-steps"]\3',
            markup,
            count=1,
            flags=re.DOTALL,
        )
        new_csp = html.escape(_content_security_policy(markup), quote=True)
        markup = re.sub(
            r'(<meta http-equiv="Content-Security-Policy" content=")[^"]*(")',
            rf"\1{new_csp}\2",
            markup,
            count=1,
        )
        report_path.write_text(markup, encoding="utf-8")
    elif fault_mode == "empty_selector":
        page.add_init_script(
            """(() => {
              const origQSA = Document.prototype.querySelectorAll;
              Document.prototype.querySelectorAll = function(sel) {
                if (sel === '.chart-container .plotly-graph-div') return [];
                return origQSA.call(this, sel);
              };
            })();"""
        )
    elif fault_mode == "partial_dom":
        page.add_init_script(
            """(() => {
              const origQSA = Document.prototype.querySelectorAll;
              Document.prototype.querySelectorAll = function(sel) {
                const list = origQSA.call(this, sel);
                if (sel === '.chart-container .plotly-graph-div') {
                  return Array.from(list).slice(0, Math.max(0, list.length - 1));
                }
                return list;
              };
            })();"""
        )
    elif fault_mode == "duplicate_dom":
        page.add_init_script(
            """(() => {
              const origQSA = Document.prototype.querySelectorAll;
              Document.prototype.querySelectorAll = function(sel) {
                const list = origQSA.call(this, sel);
                if (sel === '.chart-container .plotly-graph-div' && list.length > 1) {
                  const arr = Array.from(list);
                  arr[arr.length - 1] = arr[0];
                  return arr;
                }
                return list;
              };
            })();"""
        )

    _install_browser_probes(page)
    _open_raw(page, report_path)
    page.wait_for_function(
        "() => document.getElementById('plot-recent-closures')?.dataset.pdfReady === 'true'"
    )
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    assert page.evaluate("() => document.body.classList.contains('tabs-ready')") is False
    assert page.locator("#overview-panel").is_visible()
    assert page.locator("#trends-panel").is_visible()

    # Even if Save PDF is invoked directly in fallback mode, print must refuse with 0 print calls and 0 images.
    page.evaluate("() => document.getElementById('save-pdf').click()")
    page.wait_for_function(
        "expected => document.getElementById('pdf-export-status').textContent === expected",
        arg=PAGE.pdf_error,
    )
    assert page.evaluate("() => window.printCalls") == 0
    assert page.locator(".pdf-chart").count() == 0
    assert page.evaluate("() => document.getElementById('save-pdf').disabled") is False


def test_transient_empty_initial_selector_recovers_and_prints_all_fourteen_images(page, tmp_path):
    """Reproduces the exact audit scenario: only the initial chart selector call returns []."""
    page.add_init_script(
        """(() => {
          const origQSA = Document.prototype.querySelectorAll;
          let intercepted = false;
          Document.prototype.querySelectorAll = function(sel) {
            if (!intercepted && sel === '.chart-container .plotly-graph-div') {
              intercepted = true;
              return [];
            }
            return origQSA.call(this, sel);
          };
        })();"""
    )
    _install_browser_probes(page)
    _open_raw(page, _report(tmp_path / "transient-empty-selector.html"))
    page.wait_for_function(
        "() => document.getElementById('plot-recent-closures')?.dataset.pdfReady === 'true'"
    )
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    # Navigation did not falsely declare readiness when the initial selector returned empty.
    assert page.evaluate("() => document.body.classList.contains('tabs-ready')") is False

    # Print re-resolves from the Python-validated inventory and captures all 14 images (never 0).
    page.evaluate("() => document.getElementById('save-pdf').click()")
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator(".pdf-chart").count() == 14
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")

    # Once a readiness notification fires with the restored selector, navigation initializes cleanly.
    page.evaluate("() => document.dispatchEvent(new Event('dashboard-chart-ready'))")
    page.wait_for_function("() => document.body.classList.contains('tabs-ready')")
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 2")
    assert page.locator(".pdf-chart").count() == 14
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator("#save-pdf")).to_be_enabled()


@pytest.mark.parametrize("late_outcome", ["success", "reject", "timeout"])
def test_background_layout_recovery_cannot_overwrite_newer_selection(
    page, tmp_path, late_outcome
):
    from .test_submission_activity import _render_report as _render_staff_report

    _, path = _render_staff_report(tmp_path)
    _install_browser_probes(page, clock=True, track_resize_listeners=True)
    _open(page, path)
    _select_tab(page, "staff-panel")
    _settled(page)

    baseline_listeners = page.evaluate("() => window.__dashboardProbe.resizeListeners.count()")
    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    summary = page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')
    disclosure = page.locator('[data-chart-data="plot-submitted-by-date-activity"]')
    disclosure.locator("summary").click()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    # 1. Select Last 30 days and reject resize -> marks layout dirty.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('resize', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'dirty layout', once: false })"
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        """() => {
          const p = document.getElementById('plot-submitted-by-date-activity');
          const g = document.querySelector('[aria-label="Period for Cases submitted by staff and date"]');
          return g.getAttribute('aria-busy') === null && p.dataset.layoutDirty === 'true';
        }"""
    )

    # 2. Open and close Process guide -> dashboard-panel-change starts background layout retry.
    # Stall its resize past timeout and hold the recovery newPlot before it writes.
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.clearRules('resize');
          window.__dashboardProbe.plotly.setRule('resize', 'plot-submitted-by-date-activity', { mode: 'never' });
          window.__dashboardProbe.plotly.setRule('newPlot', 'plot-submitted-by-date-activity', { mode: 'holdBefore' });
        }"""
    )
    page.locator("#show-workflow-guide").click()
    page.locator("#close-workflow-guide").click()
    page.wait_for_function("() => window.__dashboardProbe.clock.pendingTimers().length > 0")
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('newPlot', 'plot-submitted-by-date-activity').length === 1"
    )

    # 3. Select 2025 while the older 30-day recovery newPlot is still held.
    btn_2025 = group.get_by_role("button", name="2025", exact=True)
    btn_2025.click()
    page.wait_for_function(
        """() => {
          const p = document.getElementById('plot-submitted-by-date-activity');
          const g = document.querySelector('[aria-label="Period for Cases submitted by staff and date"]');
          return g.getAttribute('aria-busy') === null && p.dataset.pdfReady === 'true' &&
            p.dataset.confirmedPeriod === '2025';
        }"""
    )
    expect(btn_2025).to_have_attribute("aria-pressed", "true")
    expect(btn_2025).to_be_focused()
    expected_2025_summary = summary.inner_text()
    expected_2025_rows = disclosure.locator("tbody tr:visible").count()
    assert expected_2025_rows > 0

    # 4. Settle the older abandoned recovery newPlot with late success, rejection, or timeout.
    if late_outcome == "success":
        assert page.evaluate(
            "() => window.__dashboardProbe.plotly.releaseMatching('newPlot', 'plot-submitted-by-date-activity')"
        ) == 1
    elif late_outcome == "reject":
        assert page.evaluate(
            "() => window.__dashboardProbe.plotly.rejectMatching('newPlot', 'plot-submitted-by-date-activity', 'late fail')"
        ) == 1
    else:
        page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    # 5. Live chart, button, summary, table rows, width, readiness, status, focus, and listeners stay on 2025.
    live = page.evaluate(
        """() => {
          const p = document.getElementById('plot-submitted-by-date-activity');
          const dates = p.data[0].customdata[0].map(c => c[1]);
          const total = p.data[0].customdata.flat().reduce((acc, c) => acc + c[2], 0);
          return {
            xLength: p.data[0].x.length,
            dates,
            total,
            minWidth: p.dataset.minWidth || '',
            cssWidth: p.style.getPropertyValue('--plot-min-width'),
            confirmedPeriod: p.dataset.confirmedPeriod || '',
            pdfReady: p.dataset.pdfReady,
            periodError: p.dataset.periodError || '',
            layoutDirty: p.dataset.layoutDirty || '',
          };
        }"""
    )
    assert live["confirmedPeriod"] == "2025"
    assert live["pdfReady"] == "true"
    assert live["periodError"] == ""
    assert live["layoutDirty"] == ""
    assert live["minWidth"] == ""
    assert live["cssWidth"] == ""
    assert live["xLength"] != 30
    assert all("2025" in label for label in live["dates"])
    assert live["total"] > 0
    expect(btn_2025).to_have_attribute("aria-pressed", "true")
    expect(btn_2025).to_be_focused()
    assert summary.inner_text() == expected_2025_summary
    expect(disclosure.locator("tbody tr:visible")).to_have_count(expected_2025_rows)
    assert group.locator('[role="status"]').inner_text().strip() == ""
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline_listeners

    # 6. Save PDF succeeds once with authentic 2025 image data.
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator(".pdf-chart").count() == 14
    capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity').pop()"
    )
    assert capture["selectedPeriod"] == "2025"
    assert capture["summaryText"] == expected_2025_summary
    assert all("2025" in cell[1] for row in capture["firstTraceCustomdata"] for cell in row)
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")


def test_print_waits_for_active_background_layout_recovery_and_captures_repaired_chart(
    page, tmp_path
):
    from .test_submission_activity import _render_report as _render_staff_report

    _, path = _render_staff_report(tmp_path)
    _install_browser_probes(page, clock=True, track_resize_listeners=True)
    _open(page, path)
    _select_tab(page, "staff-panel")
    _settled(page)
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    baseline_listeners = page.evaluate("() => window.__dashboardProbe.resizeListeners.count()")
    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')

    # Make Last 30 days layout dirty, then start background recovery via Process guide.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('resize', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'dirty layout', once: false })"
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('plot-submitted-by-date-activity').dataset.layoutDirty === 'true'"
    )

    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.clearRules('resize');
          window.__dashboardProbe.plotly.setRule('resize', 'plot-submitted-by-date-activity', { mode: 'never' });
          window.__dashboardProbe.plotly.setRule('newPlot', 'plot-submitted-by-date-activity', { mode: 'holdBefore' });
        }"""
    )
    page.locator("#show-workflow-guide").click()
    page.locator("#close-workflow-guide").click()
    page.wait_for_function("() => window.__dashboardProbe.clock.pendingTimers().length > 0")
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('newPlot', 'plot-submitted-by-date-activity').length === 1"
    )

    # Request print DURING active background recovery: must wait until recovery finishes.
    page.locator("#save-pdf").click()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.evaluate("() => window.printCalls") == 0

    # Release recovery newPlot: leaves one usable 30-day chart and completes 14-image print.
    assert page.evaluate(
        "() => window.__dashboardProbe.plotly.releaseMatching('newPlot', 'plot-submitted-by-date-activity')"
    ) == 1
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator(".pdf-chart").count() == 14
    assert page.locator("#plot-submitted-by-date-activity").count() == 1
    capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity').pop()"
    )
    assert capture["selectedPeriod"] == "recent_30d"
    assert capture["xLength"] == 30
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    expect(page.locator("#save-pdf")).to_be_enabled()
    assert page.evaluate("() => window.__dashboardProbe.resizeListeners.count()") == baseline_listeners


def test_print_observation_cells_headers_metadata_drilldowns_and_native_scaling(
    page, tmp_path
):
    from .test_submission_activity import _render_report as _render_staff_report

    cases = sample_cases()
    stress_cases = pd.concat([cases.iloc[[0]]] * 40, ignore_index=True)
    stress_cases["record_id"] = [f"synthetic-package-{i:07d}" for i in range(len(stress_cases))]
    stress_cases["item_label"] = (
        "International Transcript Evaluation | Synthetic Student 0000776 | Fictional Institution 2"
    )
    stress_cases["step_name"] = "Transcript Evaluator - Final Review"
    stress_cases["status"] = ["InProgress" if i % 2 == 0 else "NeedsReview" for i in range(len(stress_cases))]
    stress_cases["age_days"] = 160.0
    stress_cases["idle_days"] = 18.3
    stress_cases["submitted_at"] = GENERATED_AT - pd.Timedelta(days=160)
    stress_cases["last_activity_at"] = GENERATED_AT - pd.Timedelta(days=18, hours=7)
    analytics = build_analytics(
        stress_cases, config=DashboardConfig(), generated_at=GENERATED_AT
    )
    history, owners = _history_frames(analytics)
    stress_path = render_dashboard(
        df=stress_cases,
        analytics=analytics,
        history=history,
        owner_history=owners,
        output_path=tmp_path / "print-scaling.html",
    )

    _open(page, stress_path)
    expect(page.locator(".print-generated-at")).to_be_hidden()

    # Open Risk and Submission Activity drilldowns to verify pagination & borders.
    _select_tab(page, "risk-panel")
    page.locator("[data-action-bucket]:not([disabled])").first.click()
    _select_tab(page, "staff-panel")
    page.locator("#staff-volume-inspect").select_option(index=1)
    expect(page.locator("#staff-volume-drilldown")).to_be_visible()

    _prepare(page)
    page.emulate_media(media="print")
    page.set_viewport_size({"width": 980, "height": 740})

    # 1. Snapshot Generated timestamp prints on page 1.
    expect(page.locator(".print-generated-at")).to_be_visible()
    expect(page.locator(".print-generated-at")).to_contain_text(PAGE.generated_prefix)

    # 2. Sort buttons use display: contents in print (fixes Blink repeated thead) while keeping active sort highlight.
    assert page.locator(".observation-table .table-sort-button").evaluate_all(
        "btns => btns.length === 9 && btns.every(b => getComputedStyle(b).display === 'contents')"
    )
    assert page.locator('.observation-table th[aria-sort="descending"] .table-sort-button').evaluate(
        "b => getComputedStyle(b).fontWeight === '600'"
    )

    # 3. Every cell and status badge stays within its own box (no age/idle collision or pill overflow).
    cell_overflow = page.evaluate("""() => {
      const issues = [];
      for (const table of document.querySelectorAll('.observation-table, .evaluation-type-table, .action-drilldown-table')) {
        for (const cell of table.querySelectorAll('thead th, tbody td, tbody th, tfoot th, tfoot td')) {
          if (cell.scrollWidth > cell.clientWidth + 1) {
            issues.push({ type: 'cell-scroll', field: cell.dataset.field || cell.tagName, sw: cell.scrollWidth, cw: cell.clientWidth });
          }
          const rect = cell.getBoundingClientRect();
          const range = document.createRange();
          range.selectNodeContents(cell);
          const textRect = range.getBoundingClientRect();
          if (textRect.right > rect.right + 1.5) {
            issues.push({ type: 'text-right', field: cell.dataset.field || cell.tagName, overflow: Math.round((textRect.right - rect.right) * 10) / 10 });
          }
        }
        for (const badge of table.querySelectorAll('.observation-status')) {
          const br = badge.getBoundingClientRect();
          const range = document.createRange();
          range.selectNodeContents(badge);
          const tr = range.getBoundingClientRect();
          if (tr.right > br.right + 1.5) {
            issues.push({ type: 'badge-overflow', text: badge.textContent.trim(), overflow: Math.round((tr.right - br.right) * 10) / 10 });
          }
        }
      }
      return issues;
    }""")
    assert cell_overflow == []

    # 4. Evaluation footer matches body font size; drilldown cards allow page breaks; Process guide fits 1 page.
    assert page.evaluate("""() => {
      const t = document.querySelector('.evaluation-type-table');
      if (!t || !t.querySelector('tfoot th')) return true;
      return getComputedStyle(t.querySelector('tfoot th')).fontSize === getComputedStyle(t.querySelector('tbody th')).fontSize;
    }""")
    assert page.locator(".action-matrix-card").evaluate("e => getComputedStyle(e).breakInside") == "auto"
    assert page.locator("#staff-volume-card").evaluate("e => getComputedStyle(e).breakInside") == "auto"
    assert page.locator("#workflow-guide").bounding_box()["height"] <= 735
    # Process guide prints as page 2, immediately after Overview and before Operational Workload.
    assert page.evaluate("""() => {
      const overview = document.getElementById('overview-panel').getBoundingClientRect();
      const guide = document.getElementById('workflow-guide').getBoundingClientRect();
      const ops = document.getElementById('operations-panel').getBoundingClientRect();
      return overview.bottom <= guide.top + 1 && guide.bottom <= ops.top + 1;
    }""")

    # Generate PDF with Chrome's default print_background=False to verify no errors.
    pdf_bytes = page.pdf(prefer_css_page_size=True, print_background=False)
    assert pdf_bytes.startswith(b"%PDF")

    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    page.emulate_media(media="screen")
    expect(page.locator(".print-generated-at")).to_be_hidden()

    # 5. Native Cmd+P (beforeprint without #save-pdf) scales live SVGs within printable width and restores cleanly.
    page.evaluate("window.dispatchEvent(new Event('beforeprint'))")
    page.emulate_media(media="print")
    page.set_viewport_size({"width": 980, "height": 740})
    native_overflow = page.evaluate("""() => {
      return Array.from(document.querySelectorAll('.chart-container .js-plotly-plot'))
        .filter(p => p.getClientRects().length > 0)
        .map(p => {
          const cr = p.closest('.chart-container').getBoundingClientRect();
          const svg = p.querySelector('svg.main-svg');
          const sr = svg ? svg.getBoundingClientRect() : null;
          return {
            id: p.id,
            hasViewBox: Boolean(svg && svg.getAttribute('viewBox')),
            overflow: sr ? Math.round((sr.right - cr.right) * 10) / 10 : 0,
          };
        })
        .filter(item => !item.hasViewBox || item.overflow > 1.5);
    }""")
    assert native_overflow == []
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    page.emulate_media(media="screen")

    # 6. Wide staff heatmap (Last 30 days) exports with width >= dataset.minWidth.
    _, staff_path = _render_staff_report(tmp_path)
    _install_browser_probes(page)
    _open(page, staff_path)
    _select_tab(page, "staff-panel")
    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('plot-submitted-by-date-activity').dataset.confirmedPeriod === 'recent_30d' && "
        "document.getElementById('plot-submitted-by-date-activity').dataset.pdfReady === 'true'"
    )
    expected_min_w = page.evaluate(
        "() => Number(document.getElementById('plot-submitted-by-date-activity').dataset.minWidth) || 1000"
    )
    page.evaluate("""() => {
      window.__capturedWidths = {};
      const orig = Plotly.toImage;
      Plotly.toImage = (plot, opts) => {
        if (plot && plot.id) window.__capturedWidths[plot.id] = opts && opts.width;
        return orig(plot, opts);
      };
    }""")
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 1")
    captured_w = page.evaluate("() => window.__capturedWidths['plot-submitted-by-date-activity']")
    assert captured_w >= max(1000, expected_min_w)
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
