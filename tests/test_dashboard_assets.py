"""Tests for offline script asset loading, packaging inventory parity, and standalone HTML."""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect

from workflow_dashboard import dashboard_assets, diagnostics
from workflow_dashboard.dashboard_assets import SCRIPT_ASSETS, load_script_asset

from .test_dashboard_pdf import _open, _report, _select_tab, browser, page  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = REPO_ROOT / "packaging" / "WorkflowTransferDashboard.spec"
ASSETS_MODULE_PATH = REPO_ROOT / "workflow_dashboard" / "dashboard_assets.py"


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


def test_packaging_spec_reads_same_script_inventory_without_importing_dashboard():
    # Execute only the spec's _read_script_assets helper in a clean subprocess and verify
    # workflow_dashboard is never imported.
    spec_source = SPEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(spec_source, filename=str(SPEC_PATH))
    helper_node = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_read_script_assets"
    )
    helper_src = ast.get_source_segment(spec_source, helper_node)
    assert helper_src is not None

    probe = (
        "import ast, json, sys\n"
        "from pathlib import Path\n"
        f"{helper_src}\n"
        f"assets = _read_script_assets(Path({str(ASSETS_MODULE_PATH)!r}))\n"
        "imported = [m for m in sys.modules if m == 'workflow_dashboard' or m.startswith('workflow_dashboard.')]\n"
        "print(json.dumps({'assets': list(assets), 'imported': imported}))\n"
    )
    out = subprocess.check_output([sys.executable, "-c", probe], text=True)
    import json

    result = json.loads(out)
    assert result["imported"] == []
    assert tuple(result["assets"]) == SCRIPT_ASSETS

    # Every registered asset exists on disk, is in CODE_FILES, and excludes private files.
    for rel_path in SCRIPT_ASSETS:
        full_path = dashboard_assets.PACKAGE_ROOT / rel_path
        assert full_path.is_file(), f"Missing asset on disk: {rel_path}"
        assert rel_path in diagnostics.CODE_FILES
        assert not rel_path.startswith(".")
        assert ".env" not in rel_path and ".sqlite" not in rel_path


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
