"""Tests for offline script asset loading, packaging inventory parity, and standalone HTML."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest
from playwright.sync_api import expect

from workflow_dashboard import dashboard_assets, diagnostics
from workflow_dashboard.dashboard_assets import SCRIPT_ASSETS, load_script_asset

from .browser_probes import install_browser_probes
from .test_dashboard_pdf import (
    _open,
    _report,
    _select_tab,
    browser,  # noqa: F401  # pytest fixture
    page,  # noqa: F401  # pytest fixture
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = REPO_ROOT / "packaging" / "WorkflowTransferDashboard.spec"


def test_unregistered_missing_escaping_and_closing_tag_assets_are_rejected(tmp_path):
    pkg = tmp_path / "pkg"
    (pkg / "scripts").mkdir(parents=True)
    (pkg / "scripts" / "unrelated.js").write_text("console.log('nope');", encoding="utf-8")
    (pkg / "styles.css").write_text("body {}", encoding="utf-8")

    # Unregistered local files cannot enter the bundle even if present on disk.
    with pytest.raises(ValueError, match="Unregistered"):
        load_script_asset("scripts/unrelated.js", package_root=pkg)

    with pytest.raises(ValueError, match="Unregistered"):
        load_script_asset("../styles.css", package_root=pkg)

    # Missing registered asset fails loudly.
    with pytest.raises(FileNotFoundError, match="Missing required"):
        load_script_asset("scripts/categories.js", package_root=pkg)

    # Closing script tag inside a registered asset is rejected.
    (pkg / "scripts" / "categories.js").write_text(
        "const x = '</script><script>evil()</script>';", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="closing script tag"):
        load_script_asset("scripts/categories.js", package_root=pkg)


@pytest.mark.parametrize("omitted_asset", SCRIPT_ASSETS)
def test_each_registered_asset_omission_is_detected_independently(tmp_path, omitted_asset):
    pkg = tmp_path / "pkg"
    real_root = dashboard_assets.PACKAGE_ROOT
    for rel_path in SCRIPT_ASSETS:
        if rel_path == omitted_asset:
            continue
        dest = pkg / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(real_root / rel_path, dest)

    for rel_path in SCRIPT_ASSETS:
        if rel_path == omitted_asset:
            with pytest.raises(FileNotFoundError, match="Missing required"):
                load_script_asset(rel_path, package_root=pkg)
        else:
            assert load_script_asset(rel_path, package_root=pkg) == (real_root / rel_path).read_text(encoding="utf-8")


def test_packaging_spec_reads_same_script_inventory_without_importing_dashboard():
    # Execute the full PyInstaller spec in a clean subprocess with stubbed PyInstaller
    # builders so we verify both zero dashboard imports and actual app_datas/Analysis datas.
    probe = f"""
import json, sys, types
from pathlib import Path

captured = {{}}
hooks = types.ModuleType('PyInstaller.utils.hooks')
hooks.collect_all = lambda name: ([], [], [])
hooks.collect_data_files = lambda name, excludes=None: []
hooks.collect_submodules = lambda name, filter=None: []
hooks.copy_metadata = lambda name: []
pyi = types.ModuleType('PyInstaller')
utils = types.ModuleType('PyInstaller.utils')
sys.modules['PyInstaller'] = pyi
sys.modules['PyInstaller.utils'] = utils
sys.modules['PyInstaller.utils.hooks'] = hooks

class _Analysis:
    def __init__(self, scripts, **kwargs):
        captured['datas'] = list(kwargs.get('datas', []))
        self.pure = self.scripts = self.binaries = self.datas = []

ns = {{
    'SPECPATH': {str(SPEC_PATH.parent)!r},
    'Analysis': _Analysis,
    'PYZ': lambda *a, **k: None,
    'EXE': lambda *a, **k: None,
    'COLLECT': lambda *a, **k: None,
}}
exec(Path({str(SPEC_PATH)!r}).read_text(encoding='utf-8'), ns)
imported = [
    m for m in sys.modules
    if m == 'workflow_dashboard' or m.startswith('workflow_dashboard.')
]
print(json.dumps({{
    'script_assets': list(ns['script_assets']),
    'app_datas': [list(pair) for pair in ns['app_datas']],
    'analysis_datas': [list(pair) for pair in captured['datas']],
    'imported': imported,
}}))
"""
    out = subprocess.check_output([sys.executable, "-c", probe], text=True)
    result = json.loads(out)
    assert result["imported"] == []
    assert tuple(result["script_assets"]) == SCRIPT_ASSETS

    app_datas = [tuple(pair) for pair in result["app_datas"]]
    analysis_datas = [tuple(pair) for pair in result["analysis_datas"]]
    for rel_path in SCRIPT_ASSETS:
        full_path = dashboard_assets.PACKAGE_ROOT / rel_path
        assert full_path.is_file(), f"Missing asset on disk: {rel_path}"
        assert rel_path in diagnostics.CODE_FILES
        assert not rel_path.startswith(".")
        assert ".env" not in rel_path and ".sqlite" not in rel_path
        expected_entry = (
            str(REPO_ROOT / "workflow_dashboard" / rel_path),
            str(PurePosixPath("workflow_dashboard") / PurePosixPath(rel_path).parent),
        )
        assert expected_entry in app_datas
        assert expected_entry in analysis_datas


def test_copied_standalone_html_from_foreign_cwd_runs_bundled_category_script_offline(
    monkeypatch, browser, tmp_path
):
    foreign_cwd = tmp_path / "foreign-cwd"
    foreign_cwd.mkdir()
    monkeypatch.chdir(foreign_cwd)

    rendered = _report(tmp_path / "build" / "report.html")
    isolated = tmp_path / "solo"
    isolated.mkdir()
    copied = isolated / "report.html"
    shutil.copy2(rendered, copied)
    assert [p.name for p in isolated.iterdir()] == ["report.html"]

    with browser.new_context(viewport={"width": 1440, "height": 900}, offline=True) as context:
        value = context.new_page()
        errors = []
        requests = []
        value.on("pageerror", lambda err: errors.append(str(err)))
        value.on(
            "request",
            lambda req: requests.append(req.url)
            if not req.url.startswith(("file:", "data:", "blob:"))
            else None,
        )
        value.add_init_script("""window.cspViolations = [];
          document.addEventListener('securitypolicyviolation', e => {
            window.cspViolations.push(e.effectiveDirective);
          });""")
        _open(value, copied)
        _select_tab(value, "risk-panel")
        button = value.locator(".action-matrix-card .chart-category-list button").first
        button.click()
        expect(button).to_have_attribute("aria-pressed", "false")
        value.wait_for_function(
            "() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === 'legendonly'"
        )
        button.focus()
        value.keyboard.press("Enter")
        expect(button).to_have_attribute("aria-pressed", "true")
        value.wait_for_function(
            "() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === true"
        )
        assert errors == []
        assert requests == []
        assert value.evaluate("window.cspViolations") == []


def test_category_toggle_reconciles_failures_partial_mutations_and_rapid_clicks(page, tmp_path):
    install_browser_probes(page)
    _open(page, _report(tmp_path / "category-recovery.html"))
    _select_tab(page, "risk-panel")

    button = page.locator(".action-matrix-card .chart-category-list button").first
    expect(button).to_have_attribute("aria-pressed", "true")

    # 1. Rejected restyle keeps aria-pressed true (matching actual trace), zero page errors, focus preserved.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'reject', message: 'restyle rejected' })"
    )
    button.focus()
    page.keyboard.press("Enter")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    expect(button).to_have_attribute("aria-pressed", "true")
    expect(button).to_be_focused()
    assert page.evaluate("() => document.getElementById('plot-age-idle-action-matrix').data[0].visible !== 'legendonly'") is True

    # 2. Synchronous throw in restyle keeps aria-pressed true with zero page errors.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'throwSync', message: 'restyle sync throw' })"
    )
    page.keyboard.press("Space")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    expect(button).to_have_attribute("aria-pressed", "true")
    expect(button).to_be_focused()

    # 3. Partial mutation followed by rejection reconciles button with actual trace visibility.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'reject', afterCall: true, message: 'partial restyle fail' })"
    )
    button.click()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    reconciled = page.evaluate(
        """() => {
          const btn = document.querySelector('.action-matrix-card .chart-category-list button');
          const plot = document.getElementById('plot-age-idle-action-matrix');
          const actual = plot.data[0].visible !== 'legendonly' && plot.data[0].visible !== false;
          return { pressed: btn.getAttribute('aria-pressed'), actual };
        }"""
    )
    assert reconciled["pressed"] == str(reconciled["actual"]).lower()

    # 4. Rapid overlapping toggles serialize and preserve final user intent (odd=3 clicks -> opposite of start).
    start_visible = reconciled["actual"]
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('restyle', 'plot-age-idle-action-matrix', { mode: 'holdBefore' })"
    )
    button.click()
    page.wait_for_function(
        "() => window.__dashboardProbe.plotly.pending('restyle', 'plot-age-idle-action-matrix').length === 1"
    )
    button.click()
    button.click()
    page.evaluate("() => window.__dashboardProbe.plotly.releaseMatching('restyle', 'plot-age-idle-action-matrix')")
    expected_final = not start_visible
    page.wait_for_function(
        """expected => {
          const btn = document.querySelector('.action-matrix-card .chart-category-list button');
          const plot = document.getElementById('plot-age-idle-action-matrix');
          const actual = plot.data[0].visible !== 'legendonly' && plot.data[0].visible !== false;
          return actual === expected && btn.getAttribute('aria-pressed') === String(expected);
        }""",
        arg=expected_final,
    )
