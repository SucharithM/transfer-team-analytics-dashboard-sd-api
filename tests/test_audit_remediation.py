"""Comprehensive regression suite for all repository audit remediation items."""

from __future__ import annotations

import ast
import base64
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import requests
from openpyxl import load_workbook
from playwright.sync_api import Error as PlaywrightError

from tools import check_publication as checker
from workflow_dashboard import browser_auth as auth
from workflow_dashboard import desktop, diagnostics, generation
from workflow_dashboard.analytics import build_analytics
from workflow_dashboard.api_client import (
    ApiResourceLimitError,
    PaginationIntegrityError,
    WorkflowApiClient,
    derive_session_scope,
    extract_page_payload,
    records_from_source,
)
from workflow_dashboard.config import DEFAULT_API_URL, DashboardConfig, load_config
from workflow_dashboard.charts.aging import (
    workflow_aging_matrix_chart as _workflow_aging_matrix_chart,
)
from workflow_dashboard.dashboard_html import render_dashboard
from workflow_dashboard.dashboard_views import (
    latest_daily_history as _latest_daily_history,
)
from workflow_dashboard.desktop_preferences import save_output_directory
from workflow_dashboard.excel_export import export_workbook
from workflow_dashboard.history import (
    HistorySchemaError,
    build_metric_definition,
    load_history,
    store_snapshot,
)
from workflow_dashboard.normalization import normalize_records, select_workflow_population

from .test_desktop_recovery import complete


def _fake_jwt(claims: dict[str, object]) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').decode("ascii").rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).decode("ascii").rstrip("=")
    return f"{header}.{payload}.signature"


# --- Report #1: Chromium sandboxing ---


def test_browser_launch_classifies_sandbox_failure_without_fallback(monkeypatch):
    def failing_launch(**kwargs):
        assert kwargs["chromium_sandbox"] is True
        raise PlaywrightError("Failed to launch: No usable sandbox! /private/path")

    class Manager:
        def __enter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(launch=failing_launch))

        def __exit__(self, *args):
            pass

    monkeypatch.setitem(
        sys.modules,
        "playwright.sync_api",
        SimpleNamespace(
            sync_playwright=Manager,
            Error=PlaywrightError,
            TimeoutError=TimeoutError,
        ),
    )
    with pytest.raises(auth.BrowserAuthError) as error:
        auth._fetch_with_browser(
            DashboardConfig(),
            lambda _: None,
            threading.Event(),
            channel="msedge",
            inspect_only=False,
            sign_in_timeout=60,
        )
    assert error.value.code == "sandbox"
    assert "/private/path" not in str(error.value)


def _sandbox_child_worker(channel: str, ready, done):
    if os.name != "nt":
        os.setsid()
    if not ready.wait(15):
        raise SystemExit(3)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        launch_options = {"channel": channel, "headless": True, "chromium_sandbox": True}
        if channel == "msedge":
            launch_options["args"] = ["--enable-automation"]
        browser = playwright.chromium.launch(**launch_options)
        try:
            page = browser.new_page()
            page.set_content("<p>sandbox-ok</p>")
            assert page.locator("p").inner_text() == "sandbox-ok"
        finally:
            browser.close()
    done.set()


def test_process_guard_supervises_sandboxed_browser_child():
    channel = os.environ.get("DASHBOARD_PDF_BROWSER")
    if not channel:
        pytest.skip("Set DASHBOARD_PDF_BROWSER=chrome or msedge to verify sandboxed launch")
    import multiprocessing as mp
    from workflow_dashboard.process_guard import ProcessGuard

    ctx = mp.get_context("spawn")
    ready = ctx.Event()
    done = ctx.Event()
    proc = ctx.Process(target=_sandbox_child_worker, args=(channel, ready, done))
    guard = ProcessGuard()
    try:
        proc.start()
        guard.attach(proc.pid)
        ready.set()
        proc.join(60)
        assert proc.exitcode == 0
        assert done.is_set()
    finally:
        guard.close()
        if proc.is_alive():
            proc.kill()
            proc.join(5)
        proc.close()


# --- Report #2: Ambiguous count & conflicting record arrays ---


def test_count_alias_does_not_validate_pagination_and_blocks_publication(monkeypatch, tmp_path):
    pages = {
        0: {"count": 2, "records": [{"packageID": "p1"}, {"packageID": "p2"}]},
        2: {"count": 1, "records": [{"packageID": "p3"}]},
        3: {"count": 0, "records": []},
    }
    client = WorkflowApiClient(DashboardConfig(api_token="tok", api_take=2))
    monkeypatch.setattr(
        client,
        "fetch_page",
        lambda *, offset, take: extract_page_payload(pages[offset]),
    )
    records, meta = client.fetch_all_records()
    assert len(records) == 3
    assert meta["reported_total"] is None
    assert meta["pagination_validated"] is False

    with pytest.raises(PaginationIntegrityError):
        generation.generate_dashboard(
            DashboardConfig(output_dir=tmp_path / "out", history_db_path=tmp_path / "h.sqlite"),
            records,
            meta,
            source="api",
        )


def test_conflicting_record_arrays_are_rejected():
    payload = extract_page_payload(
        {
            "Item1": 1,
            "Item2": [{"packageID": "a"}],
            "records": [{"packageID": "b"}],
        }
    )
    assert payload.schema_recognized is False
    assert payload.records == []


# --- Report #3: Windows-safe date formatting ---


def test_no_posix_only_strftime_directives_in_application_source():
    pkg = Path(generation.__file__).parent
    for path in sorted(pkg.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "strftime"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                assert "%-" not in node.args[0].value, f"{path.name}: {node.args[0].value}"


def test_all_text_file_io_specifies_explicit_utf8_encoding():
    root = Path(__file__).resolve().parents[1]
    paths = [root / "desktop_launcher.py"]
    for directory in ("workflow_dashboard", "tools", "packaging", "tests"):
        paths.extend((root / directory).rglob("*.py"))
    paths.extend((root / "packaging").rglob("*.spec"))

    missing = []
    for path in sorted(paths):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            keywords = {keyword.arg: keyword.value for keyword in node.keywords}
            if "encoding" in keywords:
                continue

            if isinstance(function, ast.Attribute):
                if function.attr in {"read_text", "write_text"}:
                    missing.append(f"{path.relative_to(root)}:{node.lineno} {function.attr}()")
                    continue
                if function.attr != "open":
                    continue
                if isinstance(function.value, ast.Name) and function.value.id in {
                    "os", "webbrowser", "page", "window",
                }:
                    continue
                mode_index = 0
            elif isinstance(function, ast.Name) and function.id == "open":
                mode_index = 1
            else:
                continue

            mode = keywords.get("mode")
            if mode is None and len(node.args) > mode_index:
                mode = node.args[mode_index]
            if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" in mode.value:
                continue
            missing.append(f"{path.relative_to(root)}:{node.lineno} open()")

    assert not missing, "Text I/O calls missing encoding=\n" + "\n".join(missing)


def test_single_digit_day_labels_render_cleanly(tmp_path):
    as_of = pd.Timestamp("2026-07-08T16:00:00Z")
    records = [
        {
            "packageID": "single-day-1",
            "packageName": "No-Rule Transcript Evaluation | Demo Student | Demo School",
            "workflowName": "Workflow A",
            "stepName": "End",
            "status": "Completed",
            "submittedBy": "Staff Member A",
            "submissionDate": "2026-07-03T12:00:00",
            "lastActivityDate": "2026-07-05T12:00:00",
        }
    ]
    config = DashboardConfig(
        workflow_filter="Workflow A",
        output_dir=tmp_path / "out",
        history_db_path=tmp_path / "h.sqlite",
    )
    result = generation.generate_dashboard(
        config, records, {"pagination_validated": True}, source="api", generated_at=as_of
    )
    html_text = Path(result["outputs"]["html"]).read_text(encoding="utf-8")
    assert "Jul 3" in html_text
    assert "Peak 1 (Jul 5)" in html_text


# --- Report #4: .netrc precedence & .env token origin binding ---


def test_bearer_auth_takes_precedence_over_netrc_and_keeps_trust_env(monkeypatch, tmp_path):
    netrc_file = tmp_path / "netrc"
    netrc_file.write_text(
        "machine tenant.example.test login netrc-user password netrc-secret\n",
        encoding="utf-8",
    )
    netrc_file.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc_file))

    client = WorkflowApiClient(DashboardConfig(api_token="expected-bearer-token"))
    try:
        session = client._get_session()
        assert session.trust_env is True
        prepared = session.prepare_request(
            requests.Request("GET", DEFAULT_API_URL, auth=client._auth)
        )
        assert prepared.headers["Authorization"] == "Bearer expected-bearer-token"
    finally:
        client.close()


def test_dotenv_token_rejects_mismatched_env_url_override(monkeypatch, tmp_path):
    monkeypatch.delenv("WORKFLOW_API_TOKEN", raising=False)
    monkeypatch.delenv("ETRIEVE_API_TOKEN", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"WORKFLOW_API_URL={DEFAULT_API_URL}\nWORKFLOW_API_TOKEN=tenant-a-token\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(
        "WORKFLOW_API_URL",
        "https://other-tenant.example.test/flow/api/user-dashboard/packages",
    )
    with pytest.raises(ValueError, match="WORKFLOW_API_URL"):
        load_config(env_file=env_file, include_credentials=True)

    # Matching normalized origin/path override succeeds.
    monkeypatch.setenv(
        "WORKFLOW_API_URL",
        "https://TENANT.EXAMPLE.TEST:443/flow/api/user-dashboard/packages",
    )
    config = load_config(env_file=env_file, include_credentials=True)
    assert config.api_token == "tenant-a-token"


# --- Report #5: Data minimization, opt-in raw export & permissions ---


def test_unknown_api_fields_are_excluded_from_routine_exports_and_opt_in_raw(tmp_path):
    secret_note = "PRIVATE_UNEXPECTED_API_FIELD_999"
    records = [
        {
            "packageID": "pkg-1",
            "packageName": "No-Rule Transcript Evaluation | Demo Student | Demo College",
            "workflowName": "Workflow A",
            "stepName": "Transcript Evaluator",
            "status": "InProgress",
            "submittedBy": "Staff Member A",
            "submissionDate": "2026-07-01T12:00:00",
            "lastActivityDate": "2026-07-02T12:00:00",
            "unexpectedNested": {"internalNote": secret_note},
        }
    ]
    config = DashboardConfig(
        workflow_filter="Workflow A",
        output_dir=tmp_path / "routine",
        history_db_path=tmp_path / "history" / "workflow_history.sqlite",
    )
    as_of = pd.Timestamp("2026-07-20T16:00:00Z")
    routine = generation.generate_dashboard(
        config, records, {"pagination_validated": True}, source="api", generated_at=as_of
    )
    assert "raw_records" not in routine["outputs"]
    csv_text = Path(routine["outputs"]["csv"]).read_text(encoding="utf-8")
    html_text = Path(routine["outputs"]["html"]).read_text(encoding="utf-8")
    assert "source_payload" not in csv_text
    assert secret_note not in csv_text
    assert secret_note not in html_text

    wb = load_workbook(routine["outputs"]["excel"], data_only=True)
    try:
        for sheet in wb.worksheets:
            for row in sheet.iter_rows(values_only=True):
                for cell in row:
                    assert "source_payload" != str(cell)
                    assert secret_note not in str(cell)
    finally:
        wb.close()

    if os.name != "nt":
        assert stat.S_IMODE(Path(routine["outputs"]["csv"]).parent.stat().st_mode) == 0o700
        for key in ("csv", "html", "excel", "history_db"):
            assert stat.S_IMODE(Path(routine["outputs"][key]).stat().st_mode) == 0o600
        prefs = tmp_path / "prefs_dir" / "preferences.json"
        save_output_directory(prefs, tmp_path)
        assert stat.S_IMODE(prefs.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(prefs.stat().st_mode) == 0o600

    # Opt-in raw export writes restricted separate JSONL file.
    raw_cfg = DashboardConfig(
        workflow_filter="Workflow A",
        output_dir=tmp_path / "with-raw",
        history_db_path=tmp_path / "history" / "workflow_history.sqlite",
    )
    with_raw = generation.generate_dashboard(
        raw_cfg,
        records,
        {"pagination_validated": True},
        source="api",
        generated_at=as_of,
        include_raw_export=True,
    )
    raw_path = Path(with_raw["outputs"]["raw_records"])
    assert raw_path.name.startswith("raw_records_") and raw_path.suffix == ".jsonl"
    assert secret_note in raw_path.read_text(encoding="utf-8")
    if os.name != "nt":
        assert stat.S_IMODE(raw_path.stat().st_mode) == 0o600


def test_windows_broad_access_warning_surfaces_nonblocking_notice(monkeypatch, harness):
    monkeypatch.setattr(desktop, "check_windows_broad_access", lambda directory: True)
    monkeypatch.setattr(
        desktop,
        "fetch_and_generate",
        lambda *a, **kw: {
            "records": 1,
            "outputs": {"html": str(harness.chosen / "report.html")},
        },
    )
    (harness.chosen / "report.html").write_text("<html></html>", encoding="utf-8")
    harness.selections.append(str(harness.chosen))
    harness.app.generate()
    complete(harness)
    assert harness.app.state == desktop.DesktopState.SUCCESS
    assert "readable by other accounts" in harness.app.notice.get()


# --- Report #6: Custom export folders & settings.toml in publication checker ---


@pytest.mark.parametrize(
    "rel_path",
    [
        "custom-reports/normalized_records_2026-07-21_12-30-45-123456_EDT.csv",
        "custom-reports/transfer_credit_2026-07-21_12-30-45-123456_EDT.html",
        "custom-reports/transfer_credit_2026-07-21_12-30-45-123456_EDT.xlsx",
        "custom-reports/raw_records_2026-07-21_12-30-45-123456_EDT.jsonl",
        "custom-reports/2026-07-21_Tuesday/anything.txt",
        "workflow_dashboard/desktop_settings.toml",
        "custom-reports/.workflow-publish.lock",
        "custom-reports/.workflow-run-pending.json",
    ],
)
def test_publication_checker_rejects_custom_folder_exports_and_prefixed_settings(
    tmp_path, monkeypatch, capsys, rel_path
):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["check_publication.py", "--working-tree"])
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("synthetic student data\n", encoding="utf-8")
    assert checker.main() == 1
    assert "private artifact" in capsys.readouterr().out


def test_gitignore_blocks_custom_folder_exports():
    root = Path(__file__).resolve().parents[1]
    for sample in (
        "custom-reports/normalized_records_2026-07-21_12-30-45-123456_EDT.csv",
        "custom-reports/transfer_credit_2026-07-21_12-30-45-123456_EDT.html",
        "custom-reports/transfer_credit_2026-07-21_12-30-45-123456_EDT.xlsx",
        "custom-reports/raw_records_2026-07-21_12-30-45-123456_EDT.jsonl",
    ):
        assert (
            subprocess.run(
                ["git", "check-ignore", "--no-index", "-q", sample], cwd=root
            ).returncode
            == 0
        ), sample
    assert (
        subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", "packaging/WorkflowTransferDashboard.spec"],
            cwd=root,
        ).returncode
        == 1
    )


# --- Report #7: History scope isolation ---


def test_jwt_session_scope_and_explicit_scope_isolate_history(tmp_path):
    jwt_a = _fake_jwt(
        {
            "iss": "https://login.example.test/tenant",
            "tid": "tenant-1",
            "oid": "user-a-oid",
            "email": "usera@example.test",
            "exp": 1700000000,
        }
    )
    jwt_a_renewed = _fake_jwt(
        {
            "iss": "https://login.example.test/tenant",
            "tid": "tenant-1",
            "oid": "user-a-oid",
            "email": "usera@example.test",
            "exp": 1799999999,
            "jti": "rotated-jti",
        }
    )
    jwt_b = _fake_jwt(
        {
            "iss": "https://login.example.test/tenant",
            "tid": "tenant-1",
            "oid": "user-b-oid",
            "email": "userb@example.test",
        }
    )
    scope_a = derive_session_scope(jwt_a)
    assert scope_a is not None and re.fullmatch(r"jwt:[0-9a-f]{64}", scope_a)
    assert scope_a == derive_session_scope(jwt_a_renewed)
    scope_b = derive_session_scope(jwt_b)
    assert scope_b != scope_a
    assert "usera" not in scope_a and "user-a-oid" not in scope_a
    assert derive_session_scope("opaque-rotating-session-token") is None

    db = tmp_path / "history.sqlite"
    cfg = DashboardConfig(workflow_filter="Workflow A")
    as_of = pd.Timestamp("2026-07-20T16:00:00Z")
    df_a = normalize_records(
        [{"packageID": "a1", "workflowName": "Workflow A", "stepName": "Review", "submittedBy": "Staff Alpha"}],
        cfg,
        generated_at=as_of,
    )
    df_b = normalize_records(
        [{"packageID": "b1", "workflowName": "Workflow A", "stepName": "Review", "submittedBy": "Staff Beta"}],
        cfg,
        generated_at=as_of,
    )
    def_a = build_metric_definition(cfg, df_a, source="api", session_scope=scope_a)
    def_b = build_metric_definition(cfg, df_b, source="api", session_scope=scope_b)
    assert def_a.definition_hash != def_b.definition_hash
    store_snapshot(db, build_analytics(df_a, config=cfg, generated_at=as_of), def_a, source="api", pagination_validated=True)
    store_snapshot(db, build_analytics(df_b, config=cfg, generated_at=as_of), def_b, source="api", pagination_validated=True)

    _, owners_a, _ = load_history(db, source="api", definition_hash=def_a.definition_hash)
    _, owners_b, _ = load_history(db, source="api", definition_hash=def_b.definition_hash)
    assert set(owners_a["owner"]) == {"Staff Alpha"}
    assert set(owners_b["owner"]) == {"Staff Beta"}

    # Explicit history_scope isolates opaque-token runs too.
    def_s1 = build_metric_definition(DashboardConfig(history_scope="scope-one"), df_a, source="api")
    def_s2 = build_metric_definition(DashboardConfig(history_scope="scope-two"), df_a, source="api")
    assert def_s1.definition_hash != def_s2.definition_hash


# --- Report #8: Resource limits & Cartesian avoidance ---


def test_resource_limits_abort_cleanly(monkeypatch):
    # Byte limit enforced during streaming before JSON decode.
    big_body = b'{"total":1,"records":[{"packageID":"' + b"x" * 200 + b'"}]}'
    closed = []
    resp = SimpleNamespace(
        status_code=200,
        headers={},
        raise_for_status=lambda: None,
        iter_content=lambda chunk_size=65536: iter([big_body[:64], big_body[64:]]),
        close=lambda: closed.append(True),
    )
    monkeypatch.setattr(requests.Session, "get", lambda self, *a, **kw: resp)
    client = WorkflowApiClient(
        DashboardConfig(api_token="tok", max_response_bytes=100)
    )
    with pytest.raises(ApiResourceLimitError):
        client.fetch_page()
    assert closed == [True]
    client.close()

    # Record cap rejects reported total immediately without retry.
    calls = 0

    def page_fn(*, offset, take):
        nonlocal calls
        calls += 1
        return extract_page_payload({"Item1": 50, "Item2": [{"packageID": "p1"}]})

    capped_client = WorkflowApiClient(
        DashboardConfig(api_token="tok", max_records=10, api_take=1)
    )
    monkeypatch.setattr(capped_client, "fetch_page", page_fn)
    with pytest.raises(ApiResourceLimitError):
        capped_client.fetch_all_records()
    assert calls == 1

    # Page cap stops runaway pagination.
    page_client = WorkflowApiClient(
        DashboardConfig(api_token="tok", max_pages=1, api_take=1)
    )
    monkeypatch.setattr(
        page_client,
        "fetch_page",
        lambda *, offset, take: extract_page_payload(
            {"Item1": 5, "Item2": [{"packageID": f"p-{offset}"}]}
        ),
    )
    with pytest.raises(ApiResourceLimitError):
        page_client.fetch_all_records()


def test_submitted_by_date_activity_does_not_expand_cartesian_product():
    as_of = pd.Timestamp("2026-07-20T16:00:00Z")
    records = [
        {
            "packageID": f"p-{i}",
            "workflowName": "Workflow A",
            "stepName": "Review",
            "submittedBy": f"Staff {i:02d}",
            "submissionDate": (as_of - pd.Timedelta(days=i + 1)).isoformat(),
        }
        for i in range(50)
    ]
    cfg = DashboardConfig(workflow_filter="Workflow A")
    df = normalize_records(records, cfg, generated_at=as_of)
    analytics = build_analytics(df, config=cfg, generated_at=as_of)
    activity = analytics.chart_tables["submitted_by_date_activity"]
    assert len(activity) == 50
    assert (activity["count"] > 0).all()


# --- Report #9: Mixed-precision history timestamps ---


@pytest.mark.parametrize(
    "stamps",
    [
        [
            pd.Timestamp("2026-07-18T16:00:00Z"),
            pd.Timestamp("2026-07-19T16:00:00.123456Z"),
            pd.Timestamp("2026-07-20T16:00:00.654321Z"),
        ],
        [
            pd.Timestamp("2026-07-18T16:00:00.123456Z"),
            pd.Timestamp("2026-07-19T16:00:00Z"),
            pd.Timestamp("2026-07-20T16:00:00.654321Z"),
        ],
    ],
)
def test_mixed_precision_history_timestamps_preserve_all_days(tmp_path, stamps):
    db = tmp_path / "history.sqlite"
    cfg = DashboardConfig(workflow_filter="Workflow A")
    record = [{"packageID": "p1", "workflowName": "Workflow A", "stepName": "Review", "submittedBy": "Staff A"}]
    defn = build_metric_definition(
        cfg, normalize_records(record, cfg, generated_at=stamps[0]), source="fixture"
    )
    for stamp in stamps:
        df = normalize_records(record, cfg, generated_at=stamp)
        store_snapshot(db, build_analytics(df, config=cfg, generated_at=stamp), defn, source="fixture")

    snapshots, owners, _ = load_history(db, source="fixture", definition_hash=defn.definition_hash)
    assert len(snapshots) == 3
    assert snapshots["generated_at"].notna().all()
    assert len(_latest_daily_history(snapshots)) == 3
    assert owners["generated_at"].notna().all()

    # Corrupt timestamp raises HistorySchemaError instead of silently dropping rows.
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE snapshot_metrics SET generated_at = 'not-iso' WHERE rowid = 1")
    with pytest.raises(HistorySchemaError):
        load_history(db, source="fixture", definition_hash=defn.definition_hash)


# --- Report #10: Aliases, non-scalar IDs, 7-digit .NET dates, partial dates, fixtures ---


def test_alias_fallthrough_conflicts_and_seven_digit_dotnet_dates():
    as_of = pd.Timestamp("2026-07-22T20:00:00Z")
    cfg = DashboardConfig(workflow_filter="Workflow A")
    records = [
        {
            "packageID": "empty-alias-end",
            "workflowName": "Workflow A",
            "step_name": "",
            "stepName": "End",
            "status": "Completed",
            "submittedBy": "Staff A",
            "submissionDate": "2026-07-22T09:34:31.5171752",
            "lastActivityDate": "2026-07-22T15:36:23.4363675",
        },
        {
            "packageID": "conflict-and-partial-date",
            "workflowName": "Workflow A",
            "step_name": "Review",
            "stepName": "Other Step",
            "status": "InProgress",
            "submittedBy": "Staff A",
            "submissionDate": "2025",
            "lastActivityDate": "14:30",
        },
        {
            "packageID": "other-workflow",
            "workflowName": "Workflow B",
            "stepName": "Review",
        },
    ]
    raw_df = normalize_records(records, cfg, generated_at=as_of)
    selected = select_workflow_population(raw_df, cfg)
    end_row = selected.loc[selected["record_id"] == "empty-alias-end"].iloc[0]
    assert bool(end_row["is_terminal"]) is True
    assert pd.notna(end_row["submitted_at"])
    assert end_row["submitted_at"].microsecond == 517175

    bad_row = selected.loc[selected["record_id"] == "conflict-and-partial-date"].iloc[0]
    assert pd.isna(bad_row["submitted_at"])
    assert pd.isna(bad_row["last_activity_at"])

    analytics = build_analytics(selected, config=cfg, generated_at=as_of)
    assert analytics.backlog.empty  # Year-only "2025" must NOT enter backlog!
    exc = analytics.exceptions.loc[
        analytics.exceptions["record_id"] == "conflict-and-partial-date"
    ].iloc[0]["exception_reasons"]
    assert "Unusable case submission date" in exc
    assert "Unusable last activity date" in exc
    assert "Conflicting source field values" in exc


@pytest.mark.parametrize(
    "bad_record",
    [
        {"packageID": True},
        {"packageID": [1, 2]},
        {"packageID": {"nested": "id"}},
        {"packageID": 1.5},
        {"packageID": "id-1", "id": "id-2"},
    ],
)
def test_non_scalar_and_conflicting_package_ids_fail_validation(bad_record):
    page = extract_page_payload({"Item1": 1, "Item2": [bad_record]})
    with pytest.raises(PaginationIntegrityError):
        WorkflowApiClient._validate_page_payload(page, page_number=1)


def test_fixture_validation_checks_duplicates_and_declared_total(tmp_path):
    dup = tmp_path / "dup.json"
    dup.write_text(
        json.dumps({"Item1": 2, "Item2": [{"packageID": "A"}, {"packageID": "a"}]}),
        encoding="utf-8",
    )
    with pytest.raises(PaginationIntegrityError, match="duplicate"):
        records_from_source("fixture", DashboardConfig(fixture_path=dup))

    partial = tmp_path / "partial.json"
    partial.write_text(
        json.dumps({"Item1": 3, "Item2": [{"packageID": "A"}, {"packageID": "B"}]}),
        encoding="utf-8",
    )
    with pytest.raises(PaginationIntegrityError, match="declared total"):
        records_from_source("fixture", DashboardConfig(fixture_path=partial))
    recs, _, _ = records_from_source(
        "fixture", DashboardConfig(fixture_path=partial), allow_partial_fixture=True
    )
    assert len(recs) == 2


# --- Report #11 & #12: Exact 7-day boundary, step unification, interpretation safeguards ---


def test_exact_seven_day_boundary_step_unification_and_interpretation(tmp_path):
    as_of = pd.Timestamp("2026-07-20T16:00:00Z")
    cfg = DashboardConfig(workflow_filter="Workflow A", status_filters=("NeedsReview", "InProgress", "Completed"))
    records = [
        {
            "packageID": "below-7",
            "workflowName": "Workflow A",
            "stepName": "Review",
            "status": "InProgress",
            "submittedBy": "Staff A",
            "submissionDate": (as_of - pd.Timedelta(days=6.999)).isoformat(),
            "lastActivityDate": (as_of - pd.Timedelta(days=1)).isoformat(),
        },
        {
            "packageID": "exact-7",
            "workflowName": "Workflow A",
            "stepName": "REVIEW",
            "status": "InProgress",
            "submittedBy": "Staff A",
            "submissionDate": (as_of - pd.Timedelta(days=7.0)).isoformat(),
            "lastActivityDate": (as_of - pd.Timedelta(days=1)).isoformat(),
        },
        {
            "packageID": "above-7",
            "workflowName": "Workflow A",
            "stepName": "Review",
            "status": "InProgress",
            "submittedBy": "Staff A",
            "submissionDate": (as_of - pd.Timedelta(days=7.001)).isoformat(),
            "lastActivityDate": (as_of - pd.Timedelta(days=1)).isoformat(),
        },
        {
            "packageID": "undated-end",
            "workflowName": "Workflow A",
            "stepName": "End",
            "status": "Completed",
            "submittedBy": "Staff A",
            "submissionDate": (as_of - pd.Timedelta(days=2)).isoformat(),
            "lastActivityDate": None,
        },
    ]
    df = normalize_records(records, cfg, generated_at=as_of)
    analytics = build_analytics(df, config=cfg, generated_at=as_of, source="api")

    # Strict backlog is >7 days (only above-7), while 7-14 band includes exact-7 and above-7.
    assert analytics.snapshot_metrics["backlog_count"] == 1
    assert len(analytics.chart_tables["in_the_works_by_step"]) == 1
    assert len(analytics.chart_tables["aging_by_step"]) == 1
    assert analytics.presentation.undated_completed_count == 1
    assert "undated-end" in set(analytics.exceptions["record_id"])

    matrix = _workflow_aging_matrix_chart(analytics.chart_tables["workflow_aging_matrix"])
    annotations = [a.text for a in matrix.layout.annotations]
    assert "Under 7 days" in annotations
    assert "7+ days" in annotations
    assert "Backlog (>7 days)" not in annotations

    html_path = tmp_path / "report.html"
    xlsx_path = tmp_path / "report.xlsx"
    render_dashboard(
        df=df,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=html_path,
    )
    export_workbook(
        df=df,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=xlsx_path,
    )
    markup = html_path.read_text(encoding="utf-8")
    assert "Strict backlog (&gt;7 days): 1" in markup
    assert "Included statuses: Needs Review, In Progress, Completed" in markup
    assert "1 completed case has no usable date" in markup
    assert "not current assignee" in markup or "rather than current assignee" in markup
    assert "no recorded completions with a usable date" in markup

    wb = load_workbook(xlsx_path, data_only=True)
    try:
        assert "Included statuses: Needs Review, In Progress, Completed" in str(wb["Summary"]["A3"].value)
        assert "1 completed case has no usable completion date" in str(wb["Summary"]["A3"].value)
    finally:
        wb.close()


# --- Low #13, #14, #15: Recovery, CSV sub-second precision, build fingerprint coverage ---


def test_interrupted_run_recovery_and_csv_subsecond_precision(tmp_path):
    as_of = pd.Timestamp("2026-07-21T16:30:45.123456Z")
    cfg = DashboardConfig(
        workflow_filter="Workflow A",
        output_dir=tmp_path / "out",
        history_db_path=tmp_path / "h.sqlite",
    )
    csv_target, _, _ = generation._run_output_paths(cfg.output_dir, as_of, cfg.dashboard_title)
    run_dir = csv_target.parent
    run_dir.mkdir(parents=True, exist_ok=True)
    # Seed simulated crash leftovers.
    orphan_file = run_dir / "partial_orphan.csv"
    orphan_file.write_text("partial", encoding="utf-8")
    stale_dir = run_dir / ".workflow-run-stale"
    stale_dir.mkdir()
    (stale_dir / "tmp").write_text("x", encoding="utf-8")
    (run_dir / ".workflow-run-pending.json").write_text(
        json.dumps({"pid": 999999, "files": ["partial_orphan.csv"]}), encoding="utf-8"
    )

    records = [
        {
            "packageID": "frac-case",
            "workflowName": "Workflow A",
            "stepName": "End",
            "status": "Completed",
            "submittedBy": "Staff A",
            "submissionDate": "2026-07-20T12:00:00.999Z",
            "lastActivityDate": "2026-07-20T14:00:00Z",
        }
    ]
    result = generation.generate_dashboard(
        cfg, records, {"pagination_validated": True}, source="api", generated_at=as_of
    )
    assert not orphan_file.exists()
    assert not stale_dir.exists()
    assert not any(p.name.startswith(".") for p in run_dir.iterdir())

    exported_csv = pd.read_csv(result["outputs"]["csv"])
    assert exported_csv.loc[0, "submitted_at"] == "2026-07-20T12:00:00.999Z"
    assert exported_csv.loc[0, "last_activity_at"] == "2026-07-20T14:00:00Z"


def test_diagnostics_code_files_cover_all_application_sources():
    from workflow_dashboard.dashboard_assets import SCRIPT_ASSETS

    pkg = Path(diagnostics.__file__).parent
    actual = {
        path.relative_to(pkg).as_posix()
        for path in pkg.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and (
            path.suffix in {".py", ".css"}
            or (
                path.suffix == ".js"
                and path.relative_to(pkg).as_posix() in SCRIPT_ASSETS
            )
        )
    }
    assert set(SCRIPT_ASSETS).issubset(actual)
    assert set(diagnostics.CODE_FILES) == actual
