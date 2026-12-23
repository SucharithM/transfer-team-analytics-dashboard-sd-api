#!/usr/bin/env python3
"""Bundle audit, frozen synthetic smoke generation, and offline browser verification.

Supports Tasks 58-60 and Checkpoint D/U on Windows (and unit/local checks on macOS)
without modifying production packaging or embedding test code in shipping reports.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
RESET_OBSERVATIONS_SELECTOR = '[data-reset-observations="true"]'

DEFAULT_CUSTOM_LABELS = {
    "university_name": "Lakeside University of Arts & Applied Sciences",
    "office_name": "Office of Admissions & Academic Records",
    "team_name": "InternationalCredentialEvaluationServices",
    "dashboard_title": "InternationalCredentialEvaluationServices <Overview>",
}

FORBIDDEN_BUNDLE_NAMES = frozenset(
    {
        ".ds_store",
        ".env",
        ".pypirc",
        "desktop_settings.toml",
        "settings.toml",
        "preferences.json",
        "local_settings.py",
        ".workflow-publish.lock",
    }
)
FORBIDDEN_BUNDLE_DIRS = frozenset(
    {
        ".private",
        ".publication",
        "outputs",
        "__pycache__",
        ".pytest_cache",
    }
)
FORBIDDEN_BUNDLE_SUFFIXES = frozenset(
    {
        ".sqlite",
        ".sqlite3",
        ".sqlite-journal",
        ".sqlite-wal",
        ".sqlite-shm",
        ".db",
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".har",
        ".log",
    }
)
# PyInstaller's hook-certifi.py bundles certifi's public root CA store for requests TLS.
ALLOWED_CERTIFI_CA_BUNDLE = ("_internal", "certifi", "cacert.pem")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_script_assets_ast(assets_py: Path) -> tuple[str, ...]:
    """Parse SCRIPT_ASSETS from dashboard_assets.py without importing the package."""
    tree = ast.parse(assets_py.read_text(encoding="utf-8"), filename=str(assets_py))
    for node in tree.body:
        target = None
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target.id, node.value
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            target, value = node.targets[0].id, node.value
        if target == "SCRIPT_ASSETS" and value is not None:
            items = ast.literal_eval(value)
            if isinstance(items, tuple) and all(isinstance(item, str) for item in items):
                return items
    raise RuntimeError(f"Could not read SCRIPT_ASSETS from {assets_py}")


def prepare_packaging_assets(
    root: Path,
) -> tuple[tuple[str, ...], list[tuple[str, str]]]:
    """Refresh the build identity and return the shared PyInstaller content inventory."""
    package = root / "workflow_dashboard"
    script_assets = read_script_assets_ast(package / "dashboard_assets.py")
    build_identity_path = root / "build" / "build_identity.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "workflow_dashboard.build_identity",
            "--output",
            str(build_identity_path),
        ],
        cwd=root,
        check=True,
    )
    app_datas = [
        (str(package / "styles.css"), "workflow_dashboard"),
        (str(package / "desktop_settings.toml.example"), "workflow_dashboard"),
        (str(build_identity_path), "workflow_dashboard"),
        *[
            (
                str(package / rel_path),
                str(PurePosixPath("workflow_dashboard") / PurePosixPath(rel_path).parent),
            )
            for rel_path in script_assets
        ],
    ]
    return script_assets, app_datas


def _is_allowed_certifi_ca_bundle(rel: Path, full_path: Path | None) -> bool:
    """Allow PyInstaller's bundled certifi root CA store only when it matches certifi.where()."""
    if full_path is None:
        return False
    if tuple(part.casefold() for part in rel.parts) != ALLOWED_CERTIFI_CA_BUNDLE:
        return False
    try:
        import certifi
    except ImportError:
        return False
    source = Path(certifi.where())
    if not source.is_file() or not full_path.is_file():
        return False
    return _sha256_file(full_path) == _sha256_file(source)


def _is_forbidden_bundle_path(rel: Path, *, full_path: Path | None = None) -> bool:
    if _is_allowed_certifi_ca_bundle(rel, full_path):
        return False
    parts = [part.casefold() for part in rel.parts]
    name = rel.name.casefold()
    if any(part in FORBIDDEN_BUNDLE_DIRS for part in parts[:-1]):
        return True
    if name in FORBIDDEN_BUNDLE_NAMES:
        return True
    if name.startswith(".env") and name != ".env.example":
        return True
    if name.endswith("settings.toml") and name != "desktop_settings.toml.example":
        return True
    if name.endswith(".local.toml"):
        return True
    if rel.suffix.casefold() in FORBIDDEN_BUNDLE_SUFFIXES:
        return True
    return False


def audit_bundle(
    bundle_dir: Path,
    *,
    repo_root: Path = REPO_ROOT,
    expected_fingerprint: str | None = None,
    expected_schema: int | None = None,
) -> dict[str, Any]:
    """Audit a PyInstaller WorkflowTransferDashboard bundle against source assets."""
    bundle_dir = bundle_dir.resolve()
    internal_pkg = bundle_dir / "_internal" / "workflow_dashboard"
    source_pkg = repo_root / "workflow_dashboard"

    script_assets = read_script_assets_ast(source_pkg / "dashboard_assets.py")
    expected_files = (
        *script_assets,
        "styles.css",
        "desktop_settings.toml.example",
    )

    asset_results: list[dict[str, Any]] = []
    errors: list[str] = []

    if not internal_pkg.is_dir():
        errors.append(f"Missing packaged workflow_dashboard directory: {internal_pkg}")

    for rel in expected_files:
        src = source_pkg / PurePosixPath(rel)
        dst = internal_pkg / PurePosixPath(rel)
        src_sha = _sha256_file(src) if src.is_file() else None
        dst_sha = _sha256_file(dst) if dst.is_file() else None
        matched = src_sha is not None and dst_sha == src_sha
        asset_results.append(
            {
                "asset": rel,
                "source_bytes": src.stat().st_size if src.is_file() else None,
                "bundle_bytes": dst.stat().st_size if dst.is_file() else None,
                "sha256_match": matched,
                "sha256": dst_sha,
            }
        )
        if not dst.is_file():
            errors.append(f"Missing bundled asset: {rel}")
        elif not matched:
            errors.append(f"Byte mismatch for bundled asset: {rel}")

    if expected_fingerprint is None or expected_schema is None:
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from workflow_dashboard.diagnostics import SCHEMA, code_fingerprint

        expected_fingerprint = expected_fingerprint or code_fingerprint()
        expected_schema = expected_schema if expected_schema is not None else SCHEMA

    identity_path = internal_pkg / "build_identity.json"
    identity_payload: dict[str, Any] | None = None
    if not identity_path.is_file():
        errors.append("Missing bundled build_identity.json")
    else:
        try:
            identity_payload = json.loads(identity_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid build_identity.json: {exc}")
        else:
            if identity_payload.get("schema") != expected_schema:
                errors.append(
                    f"build_identity.json schema mismatch: {identity_payload.get('schema')} != {expected_schema}"
                )
            if identity_payload.get("fingerprint") != expected_fingerprint:
                errors.append(
                    f"build_identity.json fingerprint mismatch: {identity_payload.get('fingerprint')} != {expected_fingerprint}"
                )

    forbidden_findings: list[str] = []
    if bundle_dir.is_dir():
        for path in sorted(bundle_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(bundle_dir)
            if _is_forbidden_bundle_path(rel, full_path=path):
                forbidden_findings.append(rel.as_posix())
    if forbidden_findings:
        errors.append(f"Forbidden private/config files in bundle: {', '.join(forbidden_findings)}")

    return {
        "ok": not errors,
        "bundle_dir": str(bundle_dir),
        "script_count": len(script_assets),
        "expected_fingerprint": expected_fingerprint,
        "expected_schema": expected_schema,
        "bundle_identity": identity_payload,
        "assets": asset_results,
        "forbidden_files": forbidden_findings,
        "errors": errors,
    }


def _seed_legacy_v13_history(db_path: Path, config: Any, normalized: Any, analytics: Any) -> str:
    """Create a synthetic v13 snapshot in db_path so v15 isolation can be verified."""
    from workflow_dashboard.history import build_metric_definition, store_snapshot

    legacy_def = build_metric_definition(
        config,
        normalized,
        source="fixture",
        metric_definition_version=13,
    )
    store_snapshot(db_path, analytics, legacy_def, source="fixture")
    return legacy_def.definition_hash


def verify_v15_history_isolation(
    history_db_path: Path,
    *,
    expected_legacy_hash: str | None = None,
    expected_v15_hash: str | None = None,
) -> dict[str, Any]:
    """Inspect SQLite history to confirm v15 series isolation preserves prior snapshots."""
    with sqlite3.connect(history_db_path) as conn:
        rows = conn.execute(
            "SELECT md.metric_definition_version, sm.definition_hash, COUNT(*) "
            "FROM snapshot_metrics sm "
            "JOIN metric_definitions md ON md.definition_hash = sm.definition_hash "
            "GROUP BY md.metric_definition_version, sm.definition_hash "
            "ORDER BY md.metric_definition_version, sm.definition_hash"
        ).fetchall()
    series = [
        {"version": int(ver), "definition_hash": str(dhash), "snapshots": int(count)}
        for ver, dhash, count in rows
    ]
    errors: list[str] = []
    versions = {entry["version"] for entry in series}
    hashes = {entry["definition_hash"] for entry in series}
    if 15 not in versions:
        errors.append("Expected metric_definition_version=15 snapshots in history DB.")
    if expected_legacy_hash and expected_legacy_hash not in hashes:
        errors.append(f"Prior legacy definition hash {expected_legacy_hash} was lost or rewritten.")
    if expected_v15_hash and expected_v15_hash not in hashes:
        errors.append(f"Expected v15 definition hash {expected_v15_hash} not found.")
    if expected_legacy_hash and expected_v15_hash and expected_legacy_hash == expected_v15_hash:
        errors.append("Legacy and v15 definition hashes collided.")
    return {
        "ok": not errors,
        "history_db": str(history_db_path),
        "series": series,
        "errors": errors,
    }


def generate_smoke_reports(
    output_dir: Path,
    *,
    existing_history_db: Path | None = None,
    records: int = 400,
    seed: int = 42,
    as_of_iso: str = "2026-11-12T17:00:00Z",
) -> dict[str, Any]:
    """Generate default and custom-label synthetic reports from a clean foreign CWD.

    Designed to run identically from source or inside a frozen PyInstaller test build.
    """
    if not getattr(sys, "frozen", False) and str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))

    import pandas as pd
    from openpyxl import load_workbook

    from workflow_dashboard.analytics import build_analytics
    from workflow_dashboard.api_client import records_from_source
    from workflow_dashboard.config import DashboardConfig
    from workflow_dashboard.diagnostics import SCHEMA, code_fingerprint
    from workflow_dashboard.generation import generate_dashboard
    from workflow_dashboard.normalization import normalize_records
    from workflow_dashboard.time_utils import dashboard_timestamp
    from tools.synthetic_preview import generate_records, historical_population

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    as_of = pd.Timestamp(as_of_iso)
    if as_of.tzinfo is None:
        as_of = as_of.tz_localize("UTC")
    else:
        as_of = as_of.tz_convert("UTC")

    raw_rows = generate_records(records, seed, as_of, scenario="mixed")
    fixture_path = output_dir / "synthetic_response.json"
    fixture_path.write_text(
        json.dumps({"Item1": len(raw_rows), "Item2": raw_rows}, ensure_ascii=False),
        encoding="utf-8",
    )

    foreign_cwd = Path(tempfile.mkdtemp(prefix="foreign-cwd-", dir=output_dir))
    previous_cwd = Path.cwd()
    results: dict[str, Any] = {
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "meipass": getattr(sys, "_MEIPASS", None),
        "platform": platform.platform(),
        "python": sys.version,
        "fingerprint_schema": SCHEMA,
        "fingerprint": code_fingerprint(),
        "foreign_cwd": str(foreign_cwd),
        "reports": {},
    }

    try:
        os.chdir(foreign_cwd)
        for mode, overrides in (
            ("default", {}),
            ("custom", DEFAULT_CUSTOM_LABELS),
        ):
            mode_dir = output_dir / mode
            mode_dir.mkdir(parents=True, exist_ok=True)
            history_db = mode_dir / "history.sqlite"
            if existing_history_db is not None and existing_history_db.is_file():
                shutil.copy2(existing_history_db, history_db)

            config = DashboardConfig(
                output_dir=mode_dir,
                fixture_path=fixture_path,
                history_db_path=history_db,
                **overrides,
            )
            rows, meta, _ = records_from_source("fixture", config)
            normalized = normalize_records(rows, config, generated_at=as_of)

            # Seed one earlier v13 snapshot on the default run to verify v15 series isolation.
            legacy_hash = None
            if mode == "default":
                prior_at = dashboard_timestamp(as_of - pd.Timedelta(days=1)).tz_convert("UTC")
                prior_frame = historical_population(normalized, prior_at, report_at=as_of, seed=seed)
                prior_analytics = build_analytics(prior_frame, config=config, generated_at=prior_at)
                legacy_hash = _seed_legacy_v13_history(history_db, config, normalized, prior_analytics)

            generated = generate_dashboard(
                config,
                rows,
                meta,
                source="fixture",
                generated_at=as_of,
            )
            html_path = Path(generated["outputs"]["html"])
            xlsx_path = Path(generated["outputs"]["excel"])
            csv_path = Path(generated["outputs"]["csv"])

            wb = load_workbook(xlsx_path, read_only=True, data_only=False)
            try:
                sheet_names = list(wb.sheetnames)
                summary_title = wb.worksheets[0]["A1"].value
            finally:
                wb.close()

            history_check = verify_v15_history_isolation(
                history_db,
                expected_legacy_hash=legacy_hash,
                expected_v15_hash=generated["definition_hash"],
            )

            results["reports"][mode] = {
                "html": str(html_path),
                "html_bytes": html_path.stat().st_size,
                "excel": str(xlsx_path),
                "excel_sheets": sheet_names,
                "excel_title": summary_title,
                "csv": str(csv_path),
                "csv_bytes": csv_path.stat().st_size,
                "history_db": str(history_db),
                "definition_hash": generated["definition_hash"],
                "metric_definition_version": generated["metric_definition_version"],
                "history_isolation": history_check,
            }
    finally:
        os.chdir(previous_cwd)

    manifest = output_dir / "smoke_manifest.json"
    manifest.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def verify_offline_html(
    html_path: Path,
    *,
    browsers: list[str],
    optional_browsers: set[str] | None = None,
    label_mode: str = "default",
    pdf_dir: Path | None = None,
) -> dict[str, Any]:
    """Copy a standalone HTML file to an empty folder and verify offline in browsers."""
    from playwright.sync_api import sync_playwright

    optional_browsers = optional_browsers or set()
    html_path = html_path.resolve()
    if not html_path.is_file():
        raise FileNotFoundError(f"HTML report not found: {html_path}")

    results: dict[str, Any] = {
        "ok": True,
        "source_html": str(html_path),
        "label_mode": label_mode,
        "browsers": {},
    }

    with tempfile.TemporaryDirectory(prefix="standalone-offline-") as tmp:
        isolated_dir = Path(tmp)
        copied = isolated_dir / "report.html"
        shutil.copy2(html_path, copied)
        assert [p.name for p in isolated_dir.iterdir()] == ["report.html"]

        with sync_playwright() as playwright:
            for channel in browsers:
                try:
                    browser = playwright.chromium.launch(
                        channel=channel,
                        chromium_sandbox=True,
                        ignore_default_args=["--hide-scrollbars"],
                    )
                except Exception as exc:
                    if channel in optional_browsers:
                        results["browsers"][channel] = {
                            "status": "skipped_unavailable",
                            "reason": str(exc),
                        }
                        continue
                    results["ok"] = False
                    results["browsers"][channel] = {
                        "status": "failed_launch",
                        "reason": str(exc),
                    }
                    continue

                try:
                    version = browser.version
                    context = browser.new_context(
                        viewport={"width": 1440, "height": 900},
                        offline=True,
                    )
                    page = context.new_page()
                    page_errors: list[str] = []
                    external_requests: list[str] = []
                    page.on(
                        "pageerror",
                        lambda err, errs=page_errors: errs.append(str(err)),
                    )
                    page.on(
                        "request",
                        lambda req, reqs=external_requests: reqs.append(req.url)
                        if not req.url.startswith(("file:", "data:", "blob:"))
                        else None,
                    )
                    page.add_init_script(
                        """
                        window.__cspViolations = [];
                        document.addEventListener('securitypolicyviolation', e => {
                          window.__cspViolations.push(e.effectiveDirective);
                        });
                        window.__printCalls = 0;
                        window.print = () => { window.__printCalls++; };
                        """
                    )
                    page.goto(copied.as_uri())
                    page.wait_for_function(
                        """() => {
                          const plots = Array.from(document.querySelectorAll('.chart-container .plotly-graph-div'));
                          return plots.length === 14 && plots.every(
                            p => p.classList.contains('js-plotly-plot') && p.dataset.pdfReady === 'true'
                          );
                        }""",
                        timeout=30000,
                    )
                    page.wait_for_function(
                        "() => document.body.classList.contains('tabs-ready')",
                        timeout=15000,
                    )

                    title_text = page.title()
                    h1_text = page.locator("h1").inner_text()
                    uni_text = page.locator(".university-name").inner_text()

                    checks_failed: list[str] = []
                    if label_mode == "custom":
                        if title_text != DEFAULT_CUSTOM_LABELS["dashboard_title"]:
                            checks_failed.append(f"Unexpected custom title: {title_text!r}")
                        if h1_text != DEFAULT_CUSTOM_LABELS["dashboard_title"]:
                            checks_failed.append(f"Unexpected custom h1: {h1_text!r}")
                        if uni_text != DEFAULT_CUSTOM_LABELS["university_name"]:
                            checks_failed.append(f"Unexpected custom university: {uni_text!r}")

                    # Desktop & mobile overflow check
                    for width in (1440, 390):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.wait_for_function(
                            "() => document.getElementById('toggle-report-navigation').hidden === !matchMedia('(max-width: 900px)').matches"
                        )
                        overflow = page.evaluate(
                            "() => document.documentElement.scrollWidth > window.innerWidth"
                        )
                        if overflow:
                            checks_failed.append(f"Horizontal overflow at width {width}px")
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.wait_for_function(
                        "() => document.getElementById('toggle-report-navigation').hidden === !matchMedia('(max-width: 900px)').matches"
                    )

                    # Exercise category toggle on Risk panel
                    page.locator("#tab-risk-panel").click()
                    cat_btn = page.locator(".action-matrix-card .chart-category-list button").first
                    if cat_btn.count() > 0:
                        cat_btn.click()
                        page.wait_for_function(
                            "() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === 'legendonly'"
                        )
                        cat_btn.click()
                        page.wait_for_function(
                            "() => document.getElementById('plot-age-idle-action-matrix').data[0].visible === true"
                        )

                    # Exercise observations filter + Review all observations reset
                    page.locator("#tab-exceptions-panel").click()
                    if page.locator(".observation-table").count() > 0:
                        search = page.locator("#observation-search")
                        search_count = search.count()
                        if search_count != 1:
                            checks_failed.append(
                                f"Expected 1 #observation-search input, found {search_count}"
                            )
                        else:
                            search.fill("synthetic-package-0000001")
                            page.locator("#tab-overview-panel").click()
                            reset_link = page.locator(RESET_OBSERVATIONS_SELECTOR)
                            reset_count = reset_link.count()
                            if reset_count != 1:
                                checks_failed.append(
                                    f"Expected 1 [data-reset-observations] link, found {reset_count}"
                                )
                            else:
                                reset_link.click()
                                page.wait_for_function(
                                    "() => document.getElementById('observation-search').value === ''"
                                    " && !document.getElementById('exceptions-panel').hidden"
                                )

                    # Exercise print preparation, PDF generation, and afterprint restore
                    page.locator("#save-pdf").click()
                    page.wait_for_function("() => window.__printCalls === 1", timeout=30000)
                    pdf_images = page.locator(".pdf-chart").count()
                    if pdf_images != 14:
                        checks_failed.append(f"Expected 14 .pdf-chart images, found {pdf_images}")

                    pdf_bytes = None
                    if pdf_dir is not None:
                        pdf_dir.mkdir(parents=True, exist_ok=True)
                        pdf_out = pdf_dir / f"{label_mode}-{channel}.pdf"
                        page.emulate_media(media="print")
                        page.pdf(
                            path=str(pdf_out),
                            format="Letter",
                            landscape=True,
                            print_background=True,
                            margin={"top": "10mm", "right": "10mm", "bottom": "10mm", "left": "10mm"},
                        )
                        pdf_bytes = pdf_out.stat().st_size
                        page.emulate_media(media="screen")

                    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
                    page.wait_for_function(
                        "() => !document.getElementById('save-pdf').disabled && document.querySelectorAll('.pdf-chart').length === 0"
                    )

                    csp_violations = page.evaluate("() => window.__cspViolations")
                    if page_errors:
                        checks_failed.append(f"Page errors: {page_errors}")
                    if external_requests:
                        checks_failed.append(f"External requests: {external_requests}")
                    if csp_violations:
                        checks_failed.append(f"CSP violations: {csp_violations}")

                    browser_ok = not checks_failed
                    if not browser_ok:
                        results["ok"] = False
                    results["browsers"][channel] = {
                        "status": "passed" if browser_ok else "failed",
                        "version": version,
                        "title": title_text,
                        "h1": h1_text,
                        "university": uni_text,
                        "pdf_images": pdf_images,
                        "pdf_bytes": pdf_bytes,
                        "page_errors": page_errors,
                        "external_requests": external_requests,
                        "csp_violations": csp_violations,
                        "errors": checks_failed,
                    }
                    context.close()
                finally:
                    browser.close()

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit-bundle", help="Audit a built PyInstaller bundle.")
    p_audit.add_argument("--bundle-dir", type=Path, required=True)
    p_audit.add_argument("--output", type=Path)

    p_gen = sub.add_parser("generate-smoke", help="Generate default and custom synthetic reports.")
    p_gen.add_argument("--output-dir", type=Path, required=True)
    p_gen.add_argument("--existing-history-db", type=Path)
    p_gen.add_argument("--records", type=int, default=400)
    p_gen.add_argument("--seed", type=int, default=42)
    p_gen.add_argument("--as-of", default="2026-11-12T17:00:00Z")

    p_html = sub.add_parser("verify-offline-html", help="Verify copied standalone HTML offline.")
    p_html.add_argument("--html", type=Path, required=True)
    p_html.add_argument("--browsers", nargs="+", default=["msedge"])
    p_html.add_argument("--optional", nargs="*", default=[])
    p_html.add_argument("--label-mode", choices=("default", "custom"), default="default")
    p_html.add_argument("--pdf-dir", type=Path)
    p_html.add_argument("--output", type=Path)

    args = parser.parse_args(argv)

    if args.command == "audit-bundle":
        report = audit_bundle(args.bundle_dir)
        text = json.dumps(report, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        print(text)
        return 0 if report["ok"] else 1

    if args.command == "generate-smoke":
        report = generate_smoke_reports(
            args.output_dir,
            existing_history_db=args.existing_history_db,
            records=args.records,
            seed=args.seed,
            as_of_iso=args.as_of,
        )
        print(json.dumps(report, indent=2))
        ok = all(item["history_isolation"]["ok"] for item in report["reports"].values())
        return 0 if ok else 1

    if args.command == "verify-offline-html":
        report = verify_offline_html(
            args.html,
            browsers=list(args.browsers),
            optional_browsers=set(args.optional),
            label_mode=args.label_mode,
            pdf_dir=args.pdf_dir,
        )
        text = json.dumps(report, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        print(text)
        return 0 if report["ok"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
