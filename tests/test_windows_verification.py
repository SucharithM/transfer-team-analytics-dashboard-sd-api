"""Tests for Windows packaging, standalone reports, and history isolation."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import certifi
import pandas as pd

from tools.verify_windows_bundle import (
    REPO_ROOT,
    RESET_OBSERVATIONS_SELECTOR,
    audit_bundle,
    read_script_assets_ast,
    verify_v15_history_isolation,
)
from workflow_dashboard.analytics import build_analytics
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.diagnostics import SCHEMA, code_fingerprint
from workflow_dashboard.history import build_metric_definition, store_snapshot

from .test_analytics_cohorts import sample_cases
from .test_dashboard_pdf import _report


def test_reset_observations_selector_matches_one_rendered_link(tmp_path):
    markup = _report(tmp_path / "report.html").read_text(encoding="utf-8")
    attribute = RESET_OBSERVATIONS_SELECTOR.removeprefix("[").removesuffix("]")
    assert len(re.findall(rf"<a\b[^>]*\s{re.escape(attribute)}(?=[\s>])", markup)) == 1


def test_packaging_specs_refresh_identity_and_share_assets_without_importing_dashboard(tmp_path):
    shutil.copytree(
        REPO_ROOT / "workflow_dashboard",
        tmp_path / "workflow_dashboard",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy2(REPO_ROOT / "desktop_launcher.py", tmp_path)
    spec_names = ("WorkflowTransferDashboard.spec", "FrozenFixtureSmoke.spec")
    packaging = tmp_path / "packaging"
    packaging.mkdir()
    for name in spec_names:
        shutil.copy2(REPO_ROOT / "packaging" / name, packaging / name)
    (tmp_path / "tools").mkdir()
    shutil.copy2(REPO_ROOT / "tools" / "verify_windows_bundle.py", tmp_path / "tools")

    probe = """
import json
import sys
import types
from pathlib import Path

hooks = types.ModuleType("PyInstaller.utils.hooks")
hooks.collect_all = lambda name: ([], [], [])
hooks.collect_data_files = lambda name, **kwargs: []
hooks.collect_submodules = lambda name, **kwargs: []
hooks.copy_metadata = lambda name: []
sys.modules["PyInstaller"] = types.ModuleType("PyInstaller")
sys.modules["PyInstaller.utils"] = types.ModuleType("PyInstaller.utils")
sys.modules["PyInstaller.utils.hooks"] = hooks

class Analysis:
    def __init__(self, scripts, *, datas, **kwargs):
        self.datas = datas
        self.pure = self.scripts = self.binaries = []

identity_path = Path.cwd() / "build" / "build_identity.json"
identity_path.parent.mkdir()
results = []
for spec_name in sys.argv[1:]:
    identity_path.write_text("stale", encoding="utf-8")
    spec = Path.cwd() / "packaging" / spec_name
    ns = {
        "SPECPATH": str(spec.parent),
        "Analysis": Analysis,
        "PYZ": lambda *args, **kwargs: None,
        "EXE": lambda *args, **kwargs: None,
        "COLLECT": lambda *args, **kwargs: None,
    }
    exec(compile(spec.read_text(encoding="utf-8"), str(spec), "exec"), ns)
    results.append({
        "app_datas": ns["app_datas"],
        "analysis_datas": ns["a"].datas,
        "identity": json.loads(identity_path.read_text(encoding="utf-8")),
        "dashboard_imports": [
            name for name in sys.modules
            if name == "workflow_dashboard" or name.startswith("workflow_dashboard.")
        ],
    })
print(json.dumps(results))
"""
    production, smoke = json.loads(
        subprocess.check_output(
            [sys.executable, "-c", probe, *spec_names], cwd=tmp_path, text=True
        )
    )
    expected_identity = {"schema": SCHEMA, "fingerprint": code_fingerprint()}
    identity_entry = [str(tmp_path / "build" / "build_identity.json"), "workflow_dashboard"]
    for result in (production, smoke):
        assert result["dashboard_imports"] == []
        assert result["identity"] == expected_identity
        assert result["analysis_datas"] == result["app_datas"]
        assert identity_entry in result["app_datas"]
    assert smoke["app_datas"] == production["app_datas"]


def _stage_valid_bundle(bundle_dir: Path) -> Path:
    src_pkg = REPO_ROOT / "workflow_dashboard"
    dst_pkg = bundle_dir / "_internal" / "workflow_dashboard"
    dst_pkg.mkdir(parents=True, exist_ok=True)
    for rel in (
        *read_script_assets_ast(src_pkg / "dashboard_assets.py"),
        "styles.css",
        "desktop_settings.toml.example",
    ):
        target = dst_pkg / PurePosixPath(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_pkg / PurePosixPath(rel), target)
    (dst_pkg / "build_identity.json").write_text(
        json.dumps({"schema": SCHEMA, "fingerprint": code_fingerprint()}),
        encoding="utf-8",
    )
    return bundle_dir


def test_audit_bundle_passes_on_matching_staged_assets(tmp_path):
    bundle = _stage_valid_bundle(tmp_path / "WorkflowTransferDashboard")
    result = audit_bundle(bundle)
    assert result["ok"] is True
    assert result["script_count"] == 11
    assert result["errors"] == []
    assert result["forbidden_files"] == []
    assert all(item["sha256_match"] for item in result["assets"])


def test_audit_bundle_allows_exact_certifi_ca_bundle_and_rejects_other_pems(tmp_path):
    bundle = _stage_valid_bundle(tmp_path / "WorkflowTransferDashboard")
    ca_dst = bundle / "_internal" / "certifi" / "cacert.pem"
    ca_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(certifi.where()), ca_dst)

    valid = audit_bundle(bundle)
    assert valid["ok"] is True
    assert valid["forbidden_files"] == []

    # Any .pem outside _internal/certifi/cacert.pem remains forbidden even if bytes match.
    stray = bundle / "_internal" / "workflow_dashboard" / "cacert.pem"
    shutil.copy2(Path(certifi.where()), stray)
    with_stray = audit_bundle(bundle)
    assert with_stray["ok"] is False
    assert with_stray["forbidden_files"] == ["_internal/workflow_dashboard/cacert.pem"]
    stray.unlink()

    # A tampered or replaced _internal/certifi/cacert.pem is also rejected.
    ca_dst.write_text("tampered certificate store\n", encoding="utf-8")
    tampered = audit_bundle(bundle)
    assert tampered["ok"] is False
    assert tampered["forbidden_files"] == ["_internal/certifi/cacert.pem"]


def test_audit_bundle_detects_missing_tampered_fingerprint_and_private_files(tmp_path):
    bundle = _stage_valid_bundle(tmp_path / "WorkflowTransferDashboard")
    dst_pkg = bundle / "_internal" / "workflow_dashboard"

    # Remove one script, tamper another, mismatch fingerprint, and drop a private file.
    (dst_pkg / "scripts" / "chart-runtime.js").unlink()
    (dst_pkg / "scripts" / "print.js").write_text("// modified\n", encoding="utf-8")
    (dst_pkg / "build_identity.json").write_text(
        json.dumps({"schema": SCHEMA, "fingerprint": "0" * 64}),
        encoding="utf-8",
    )
    (dst_pkg / "desktop_settings.toml").write_text('api_url = "https://example.test"\n', encoding="utf-8")

    result = audit_bundle(bundle)
    assert result["ok"] is False
    joined = "\n".join(result["errors"])
    assert "Missing bundled asset: scripts/chart-runtime.js" in joined
    assert "Byte mismatch for bundled asset: scripts/print.js" in joined
    assert "fingerprint mismatch" in joined
    assert "_internal/workflow_dashboard/desktop_settings.toml" in result["forbidden_files"]


def test_verify_v15_history_isolation_detects_preserved_legacy_and_v15_series(tmp_path):
    config = DashboardConfig(output_dir=tmp_path, history_db_path=tmp_path / "history.sqlite")
    df = sample_cases()
    analytics = build_analytics(
        df,
        config=config,
        generated_at=pd.Timestamp("2026-11-12T17:00:00Z"),
    )

    v13_def = build_metric_definition(config, df, source="fixture", metric_definition_version=13)
    v15_def = build_metric_definition(config, df, source="fixture", metric_definition_version=15)
    store_snapshot(config.history_db_path, analytics, v13_def, source="fixture")
    store_snapshot(config.history_db_path, analytics, v15_def, source="fixture")

    report = verify_v15_history_isolation(
        config.history_db_path,
        expected_legacy_hash=v13_def.definition_hash,
        expected_v15_hash=v15_def.definition_hash,
    )
    assert report["ok"] is True
    assert {entry["version"] for entry in report["series"]} == {13, 15}
