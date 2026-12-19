"""Browser checks are opt-in: DASHBOARD_PDF_BROWSER=chrome (or msedge)."""

import base64
import hashlib
from html.parser import HTMLParser
import json
import os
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


def _open_raw(page, path, *, fragment=""):
    """Navigate without waiting for chart readiness or tab initialization."""
    page.goto(path.resolve().as_uri() + fragment)


def _install_browser_probes(
    page,
    *,
    plotly_rules=(),
    clock=False,
    clock_min_managed_ms=1000,
):
    """Install test-scoped Plotly, print-spy, and optional controlled-clock probes."""
    config_json = json.dumps(
        {
            "plotlyRules": list(plotly_rules),
            "clock": bool(clock),
            "clockMinManagedMs": int(clock_min_managed_ms),
        }
    )
    page.add_init_script(
        f"""(() => {{
  const config = {config_json};
  const plotlyRules = config.plotlyRules.map(rule => ({{ once: true, ...rule }}));
  const plotlyCalls = [];
  const imageCaptures = [];
  const pendingMap = new Map();
  let seqCounter = 0;
  let tokenCounter = 0;

  const resolvePlotId = target => {{
    if (typeof target === 'string') return target;
    if (target && typeof target.id === 'string') return target.id;
    return '';
  }};

  const capturePlotState = target => {{
    const plot = typeof target === 'string' ? document.getElementById(target) : target;
    const plotId = resolvePlotId(target);
    const card = plot && plot.closest ? plot.closest('.chart-container') : null;
    const pressed = card ? card.querySelector('[data-trend-year][aria-pressed="true"]') : null;
    const summary = card ? card.querySelector('[data-trend-summary]') : null;
    const mtd = card ? card.querySelector('[data-trend-mtd-legend]') : null;
    const firstTrace = plot && Array.isArray(plot.data) && plot.data[0] ? plot.data[0] : null;
    const xVals = firstTrace && Array.isArray(firstTrace.x) ? firstTrace.x : [];
    const visibleTraces = plot && Array.isArray(plot.data)
      ? plot.data.map(trace => trace.visible === undefined ? true : trace.visible)
      : [];
    return {{
      plotId,
      xLength: xVals.length,
      xFirst: xVals.length ? String(xVals[0]) : null,
      xLast: xVals.length ? String(xVals[xVals.length - 1]) : null,
      visibleTraces,
      selectedPeriod: pressed ? pressed.dataset.trendYear : null,
      selectedLabel: pressed ? pressed.textContent : null,
      summaryText: summary ? summary.textContent : null,
      mtdLegendHidden: mtd ? Boolean(mtd.hidden) : null,
      minWidth: plot && plot.dataset ? (plot.dataset.minWidth || null) : null,
      clientWidth: plot ? plot.clientWidth : null,
      fullLayoutWidth: plot && plot._fullLayout ? plot._fullLayout.width : null,
      fullLayoutHeight: plot && plot._fullLayout ? plot._fullLayout.height : null,
    }};
  }};

  const takeRule = (op, plotId) => {{
    for (let i = 0; i < plotlyRules.length; i++) {{
      const rule = plotlyRules[i];
      if (rule.op !== op) continue;
      if (rule.plotId && rule.plotId !== '*' && rule.plotId !== plotId) continue;
      if (rule.once !== false) plotlyRules.splice(i, 1);
      return rule;
    }}
    return null;
  }};

  const wrapMethod = (op, originalFn) => function(target, ...rest) {{
    const plotId = resolvePlotId(target);
    const seq = ++seqCounter;
    const callRecord = {{ seq, op, plotId }};
    plotlyCalls.push(callRecord);
    if (op === 'toImage') {{
      imageCaptures.push(capturePlotState(target));
    }}
    const rule = takeRule(op, plotId);
    if (!rule || rule.mode === 'pass') {{
      return originalFn(target, ...rest);
    }}
    if (rule.mode === 'throwSync') {{
      throw new Error(rule.message || ('Synthetic sync throw in ' + op));
    }}
    if (rule.mode === 'reject') {{
      if (rule.afterCall) {{
        return Promise.resolve(originalFn(target, ...rest)).then(() =>
          Promise.reject(new Error(rule.message || ('Synthetic post-call rejection in ' + op)))
        );
      }}
      return Promise.reject(new Error(rule.message || ('Synthetic rejection in ' + op)));
    }}
    if (rule.mode === 'never') {{
      if (rule.afterCall) {{
        Promise.resolve(originalFn(target, ...rest)).catch(() => {{}});
      }}
      return new Promise(() => {{}});
    }}
    if (rule.mode === 'holdBefore') {{
      const tokenId = ++tokenCounter;
      return new Promise((resolve, reject) => {{
        pendingMap.set(tokenId, {{
          id: tokenId,
          op,
          plotId,
          mode: 'holdBefore',
          release: () => {{
            pendingMap.delete(tokenId);
            try {{
              Promise.resolve(originalFn(target, ...rest)).then(resolve, reject);
            }} catch (err) {{
              reject(err);
            }}
          }},
          reject: msg => {{
            pendingMap.delete(tokenId);
            reject(new Error(msg || rule.message || ('Synthetic held rejection in ' + op)));
          }},
        }});
      }});
    }}
    if (rule.mode === 'holdAfter') {{
      const tokenId = ++tokenCounter;
      return Promise.resolve(originalFn(target, ...rest)).then(result => new Promise((resolve, reject) => {{
        pendingMap.set(tokenId, {{
          id: tokenId,
          op,
          plotId,
          mode: 'holdAfter',
          release: () => {{
            pendingMap.delete(tokenId);
            resolve(result);
          }},
          reject: msg => {{
            pendingMap.delete(tokenId);
            reject(new Error(msg || rule.message || ('Synthetic post-call held rejection in ' + op)));
          }},
        }});
      }}));
    }}
    return originalFn(target, ...rest);
  }};

  const instrumentPlotly = lib => {{
    if (!lib || lib.__dashboardProbeWrapped) return lib;
    lib.__dashboardProbeWrapped = true;
    const origNewPlot = lib.newPlot.bind(lib);
    const origReact = lib.react.bind(lib);
    const origRestyle = lib.restyle.bind(lib);
    const origToImage = lib.toImage.bind(lib);
    lib.newPlot = wrapMethod('newPlot', origNewPlot);
    lib.react = wrapMethod('react', origReact);
    lib.restyle = wrapMethod('restyle', origRestyle);
    lib.toImage = wrapMethod('toImage', origToImage);
    if (lib.Plots && typeof lib.Plots.resize === 'function') {{
      const origResize = lib.Plots.resize.bind(lib.Plots);
      lib.Plots.resize = wrapMethod('resize', origResize);
    }}
    return lib;
  }};

  let currentPlotly = window.Plotly;
  if (currentPlotly) {{
    instrumentPlotly(currentPlotly);
  }} else {{
    Object.defineProperty(window, 'Plotly', {{
      configurable: true,
      get() {{ return currentPlotly; }},
      set(val) {{
        currentPlotly = instrumentPlotly(val);
      }},
    }});
  }}

  // Print spy (preserves window.printCalls compatibility)
  const printState = {{
    mode: 'pass',
    throwMessage: 'Synthetic print failure',
    calls: [],
  }};
  window.printCalls = 0;
  window.print = () => {{
    if (printState.mode === 'throw') {{
      throw new Error(printState.throwMessage);
    }}
    window.printCalls++;
    const summaries = {{}};
    document.querySelectorAll('[data-trend-summary]').forEach(el => {{
      summaries[el.dataset.trendSummary] = el.textContent;
    }});
    const pressed = {{}};
    document.querySelectorAll('[data-trend-year][aria-pressed="true"]').forEach(btn => {{
      pressed[btn.getAttribute('aria-controls')] = btn.dataset.trendYear;
    }});
    printState.calls.push({{
      index: window.printCalls,
      pdfPrepared: document.body.classList.contains('pdf-prepared'),
      pdfChartCount: document.querySelectorAll('.pdf-chart').length,
      summaries,
      pressed,
    }});
  }};

  // Optional controlled clock for deterministic deadline testing
  let clockApi = null;
  if (config.clock) {{
    const origSetTimeout = window.setTimeout.bind(window);
    const origClearTimeout = window.clearTimeout.bind(window);
    const origDateNow = Date.now.bind(Date);
    const origPerfNow = performance.now.bind(performance);
    const minManaged = config.clockMinManagedMs;
    let virtualOffset = 0;
    let nextTimerId = 900000;
    const timers = new Map();

    const nowDate = () => origDateNow() + virtualOffset;
    const nowPerf = () => origPerfNow() + virtualOffset;
    Date.now = nowDate;
    performance.now = nowPerf;

    window.setTimeout = (fn, delay = 0, ...args) => {{
      const ms = Number(delay) || 0;
      if (ms < minManaged) {{
        return origSetTimeout(fn, ms, ...args);
      }}
      const id = ++nextTimerId;
      timers.set(id, {{
        id,
        fn,
        args,
        delay: ms,
        fireAt: nowPerf() + ms,
      }});
      return id;
    }};
    window.clearTimeout = id => {{
      if (timers.has(id)) {{
        timers.delete(id);
        return;
      }}
      origClearTimeout(id);
    }};
    clockApi = {{
      advance: ms => {{
        const target = nowPerf() + Number(ms);
        while (true) {{
          let earliest = null;
          for (const entry of timers.values()) {{
            if (entry.fireAt <= target && (!earliest || entry.fireAt < earliest.fireAt)) {{
              earliest = entry;
            }}
          }}
          if (!earliest) break;
          timers.delete(earliest.id);
          const delta = earliest.fireAt - nowPerf();
          if (delta > 0) virtualOffset += delta;
          if (typeof earliest.fn === 'function') {{
            earliest.fn(...earliest.args);
          }}
        }}
        const rem = target - nowPerf();
        if (rem > 0) virtualOffset += rem;
      }},
      pendingTimers: () => Array.from(timers.values()).map(t => ({{
        id: t.id,
        delay: t.delay,
        remaining: Math.max(0, t.fireAt - nowPerf()),
      }})),
    }};
  }}

  // Optional Image.prototype.decode override support
  const origDecode = HTMLImageElement.prototype.decode;
  let decodeRule = null;
  let decodePending = null;
  HTMLImageElement.prototype.decode = function(...args) {{
    if (!decodeRule) return origDecode.apply(this, args);
    const rule = decodeRule;
    if (rule.once !== false) decodeRule = null;
    if (rule.mode === 'reject') {{
      return Promise.reject(new Error(rule.message || 'Synthetic decode rejection'));
    }}
    if (rule.mode === 'hold') {{
      return new Promise((resolve, reject) => {{
        decodePending = {{
          release: () => {{
            decodePending = null;
            origDecode.apply(this, args).then(resolve, reject);
          }},
          reject: msg => {{
            decodePending = null;
            reject(new Error(msg || 'Synthetic held decode rejection'));
          }},
        }};
      }});
    }}
    if (rule.mode === 'never') {{
      return new Promise(() => {{}});
    }}
    return origDecode.apply(this, args);
  }};

  window.__dashboardProbe = {{
    plotly: {{
      calls: plotlyCalls,
      imageCaptures,
      setRule: (op, plotId, rule) => {{
        plotlyRules.push({{ once: true, op, plotId, ...rule }});
      }},
      clearRules: op => {{
        for (let i = plotlyRules.length - 1; i >= 0; i--) {{
          if (!op || plotlyRules[i].op === op) plotlyRules.splice(i, 1);
        }}
      }},
      pending: (op, plotId) => Array.from(pendingMap.values())
        .filter(item => (!op || item.op === op) && (!plotId || item.plotId === plotId))
        .map(item => ({{ id: item.id, op: item.op, plotId: item.plotId, mode: item.mode }})),
      release: id => {{
        const entry = pendingMap.get(id);
        if (entry) entry.release();
        return Boolean(entry);
      }},
      reject: (id, message) => {{
        const entry = pendingMap.get(id);
        if (entry) entry.reject(message);
        return Boolean(entry);
      }},
      releaseMatching: (op, plotId) => {{
        let count = 0;
        for (const entry of Array.from(pendingMap.values())) {{
          if ((!op || entry.op === op) && (!plotId || entry.plotId === plotId)) {{
            entry.release();
            count++;
          }}
        }}
        return count;
      }},
      rejectMatching: (op, plotId, message) => {{
        let count = 0;
        for (const entry of Array.from(pendingMap.values())) {{
          if ((!op || entry.op === op) && (!plotId || entry.plotId === plotId)) {{
            entry.reject(message);
            count++;
          }}
        }}
        return count;
      }},
    }},
    print: {{
      get calls() {{ return printState.calls; }},
      setMode: (mode, message) => {{
        printState.mode = mode;
        if (message) printState.throwMessage = message;
      }},
      reset: () => {{
        printState.mode = 'pass';
        printState.calls.length = 0;
        window.printCalls = 0;
      }},
    }},
    clock: clockApi,
    imageDecode: {{
      setRule: rule => {{ decodeRule = rule; }},
      hasPending: () => Boolean(decodePending),
      release: () => {{ if (decodePending) decodePending.release(); }},
      reject: msg => {{ if (decodePending) decodePending.reject(msg); }},
    }},
  }};
}})();"""
    )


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
