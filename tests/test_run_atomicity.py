import argparse
import json
import os
import sqlite3
from pathlib import Path

from openpyxl import load_workbook
import pandas as pd
import pytest

from workflow_dashboard import __main__ as cli
from workflow_dashboard import generation
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.api_client import PaginationIntegrityError
from workflow_dashboard.history import build_metric_definition, store_snapshot

from .test_analytics_cohorts import build_sample_analytics
from .test_analytics_cohorts import sample_cases


@pytest.fixture(autouse=True)
def _isolate_from_local_dotenv(monkeypatch, tmp_path):
    """Prevent repo-root .env overrides from leaking into CLI fixture atomicity tests."""
    original_load_config = cli.load_config
    isolated_env = tmp_path / ".isolated.env"
    for key in ("WORKFLOW_FILTER", "WORKFLOW_API_URL", "WORKFLOW_API_TOKEN", "ETRIEVE_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        cli,
        "load_config",
        lambda **kwargs: original_load_config(env_file=isolated_env, **kwargs),
    )


def _run_args(tmp_path: Path, *, output_dir: Path | None = None) -> argparse.Namespace:
    return argparse.Namespace(
        source="fixture",
        output_dir=output_dir or tmp_path / "outputs",
        fixture_path=Path("data/sample_api_response.json"),
        history_db=tmp_path / "history.sqlite",
    )


def _output_files(output_dir: Path) -> list[Path]:
    if not output_dir.is_dir():
        return []
    return [path for path in output_dir.rglob("*") if path.is_file()]


def _snapshot_count(db_path: Path) -> int:
    with sqlite3.connect(db_path) as connection:
        return connection.execute("SELECT COUNT(*) FROM snapshot_metrics").fetchone()[0]


def _sample_definition():
    return build_metric_definition(
        DashboardConfig(),
        sample_cases(),
        source="fixture",
    )


def test_empty_api_population_exports_all_files_and_zero_history(tmp_path):
    config = DashboardConfig(
        output_dir=tmp_path / "outputs", history_db_path=tmp_path / "history.sqlite"
    )
    result = generation.generate_dashboard(
        config,
        [],
        {"pagination_validated": True},
        source="api",
        generated_at=pd.Timestamp("2026-11-03T17:00:00Z"),
    )
    assert result["records"] == 0
    assert pd.read_csv(result["outputs"]["csv"]).empty
    assert "Open Cases" in Path(result["outputs"]["html"]).read_text(encoding="utf-8")
    workbook = load_workbook(result["outputs"]["excel"], read_only=True)
    try:
        assert len(list(workbook["Normalized Records"].values)) == 1
    finally:
        workbook.close()
    with sqlite3.connect(config.history_db_path) as connection:
        assert connection.execute(
            "SELECT total_records, in_the_works_count FROM snapshot_metrics"
        ).fetchall() == [(0, 0)]


@pytest.mark.parametrize('metadata', [{'pagination_validated': False}, {}])
def test_unvalidated_api_generation_preserves_files_and_history(tmp_path, metadata):
    config = DashboardConfig(output_dir=tmp_path / 'new-output', history_db_path=tmp_path / 'history.sqlite')
    config.history_db_path.write_bytes(b'existing history')
    with pytest.raises(PaginationIntegrityError):
        generation.generate_dashboard(config, [], metadata, source='api')
    assert not config.output_dir.exists()
    assert config.history_db_path.read_bytes() == b'existing history'


def test_output_directory_failure_writes_no_history(tmp_path, capsys) -> None:
    output_file = tmp_path / "output-is-a-file"
    output_file.write_text("not a directory", encoding="utf-8")
    args = _run_args(tmp_path, output_dir=output_file)

    assert cli.run_command(args) == 2
    output = capsys.readouterr().out
    assert "Check file access" in output
    assert str(output_file) not in output

    assert not args.history_db.exists()


def test_late_writer_failure_publishes_nothing_and_preserves_history(
    monkeypatch, tmp_path, capsys
) -> None:
    args = _run_args(tmp_path)
    store_snapshot(
        args.history_db,
        build_sample_analytics(),
        _sample_definition(),
        source="fixture",
    )

    def fail_workbook(**kwargs) -> None:
        raise RuntimeError("workbook failed")

    monkeypatch.setattr(generation, "export_workbook", fail_workbook)

    assert cli.run_command(args) == 2
    output = capsys.readouterr().out
    assert json.loads(output)["error"]
    assert "workbook failed" not in output

    assert _snapshot_count(args.history_db) == 1
    assert _output_files(args.output_dir) == []
    assert not any(
        path.name.startswith(".workflow-run-") for path in args.output_dir.rglob("*")
    )


def test_partial_publication_is_removed_before_history_commit(
    monkeypatch, tmp_path, capsys
) -> None:
    args = _run_args(tmp_path)
    real_replace = os.replace
    replace_calls = 0

    def fail_second_replace(source, destination) -> None:
        nonlocal replace_calls
        replace_calls += 1
        if replace_calls == 2:
            raise OSError("publish failed")
        real_replace(source, destination)

    monkeypatch.setattr(generation.os, "replace", fail_second_replace)

    assert cli.run_command(args) == 2
    assert "publish failed" not in capsys.readouterr().out

    assert replace_calls == 2
    assert not args.history_db.exists()
    assert _output_files(args.output_dir) == []


def test_history_failure_removes_published_artifacts(
    monkeypatch, tmp_path, capsys
) -> None:
    args = _run_args(tmp_path)

    def fail_history(*args, **kwargs) -> None:
        raise sqlite3.OperationalError("history failed")

    monkeypatch.setattr(generation, "store_prepared_snapshot", fail_history)

    assert cli.run_command(args) == 2
    assert "history failed" not in capsys.readouterr().out

    assert not args.history_db.exists()
    assert _output_files(args.output_dir) == []


def test_success_publishes_complete_set_and_commits_rendered_run(
    tmp_path, capsys
) -> None:
    args = _run_args(tmp_path)

    assert cli.run_command(args) == 0
    result = json.loads(capsys.readouterr().out)

    output_paths = {
        name: Path(path)
        for name, path in result["outputs"].items()
        if name != "history_db"
    }
    assert set(output_paths) == {"csv", "html", "excel"}
    assert all(
        path.is_file() and path.stat().st_size > 0 for path in output_paths.values()
    )
    assert _snapshot_count(args.history_db) == 1

    with sqlite3.connect(args.history_db) as connection:
        owners = connection.execute(
            "SELECT owner FROM owner_workload_history WHERE run_id = ?",
            (result["run_id"],),
        ).fetchall()
    assert {owner for (owner,) in owners} == set(
        pd.read_csv(output_paths["csv"]).loc[lambda rows: ~rows["is_terminal"], "owner"]
    )

    workbook = load_workbook(output_paths["excel"], read_only=True)
    history_rows = list(workbook["History Trends"].iter_rows(values_only=True))
    run_id_column = history_rows[0].index("run_id")
    assert result["run_id"] in {row[run_id_column] for row in history_rows[1:]}


def _mixed_workflow_records() -> list[dict[str, str]]:
    base = {
        "stepName": "Review",
        "status": "InProgress",
        "submittedBy": "Staff Member A",
        "submissionDate": "2026-07-01T12:00:00Z",
        "lastActivityDate": "2026-07-20T12:00:00Z",
    }
    return [
        {
            **base,
            "packageID": "included",
            "packageName": "Included package",
            "workflowName": "Workflow A",
        },
        {
            **base,
            "packageID": "excluded",
            "packageName": "Excluded package",
            "workflowName": "Workflow B",
        },
    ]


def _fixture_fetch_meta(record_count: int) -> dict[str, object]:
    return {
        "pages": 1,
        "attempts": 1,
        "requested_take": None,
        "reported_total": record_count,
        "retrieved_records": record_count,
        "unique_records": None,
        "duplicate_records": None,
        "pagination_validated": False,
    }


def test_population_validation_failure_writes_nothing(
    monkeypatch, tmp_path, capsys
) -> None:
    args = _run_args(tmp_path)
    config = DashboardConfig(
        output_dir=args.output_dir,
        fixture_path=args.fixture_path,
        history_db_path=args.history_db,
    )
    records = _mixed_workflow_records()
    monkeypatch.setattr(cli, "load_config", lambda **kwargs: config)
    monkeypatch.setattr(
        cli,
        "records_from_source",
        lambda source, config: (records, _fixture_fetch_meta(len(records)), {}),
    )

    assert cli.run_command(args) == 2

    result = json.loads(capsys.readouterr().out)
    assert "Check the configured workflow" in result["error"]
    assert all(record["workflowName"] not in result["error"] for record in records)
    assert not args.output_dir.exists()
    assert not args.history_db.exists()


def test_filtered_population_reaches_every_artifact_and_history(
    monkeypatch, tmp_path, capsys
) -> None:
    args = _run_args(tmp_path)
    config = DashboardConfig(
        workflow_filter="workflow a",
        output_dir=args.output_dir,
        fixture_path=args.fixture_path,
        history_db_path=args.history_db,
    )
    records = _mixed_workflow_records()
    monkeypatch.setattr(cli, "load_config", lambda **kwargs: config)
    monkeypatch.setattr(
        cli,
        "records_from_source",
        lambda source, config: (records, _fixture_fetch_meta(len(records)), {}),
    )

    assert cli.run_command(args) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["fetch"]["retrieved_records"] == 2
    assert result["records"] == 1

    normalized = pd.read_csv(result["outputs"]["csv"])
    assert normalized["record_id"].tolist() == ["included"]
    assert normalized["workflow_name"].tolist() == ["Workflow A"]

    workbook = load_workbook(result["outputs"]["excel"], read_only=True)
    normalized_rows = list(workbook["Normalized Records"].iter_rows(values_only=True))
    record_id_column = normalized_rows[0].index("package_id")
    assert [row[record_id_column] for row in normalized_rows[1:]] == ["included"]

    with sqlite3.connect(args.history_db) as connection:
        stored_count = connection.execute(
            "SELECT total_records FROM snapshot_metrics"
        ).fetchone()[0]
        definition_json = connection.execute(
            "SELECT definition_json FROM metric_definitions"
        ).fetchone()[0]
    assert stored_count == 1
    assert json.loads(definition_json)["population"] == {
        "includes_unnamed_workflow": False,
        "source": "fixture",
        "source_identity": str(args.fixture_path.resolve()),
        "workflow_filter": "workflow a",
        "workflow_names": ["workflow a"],
    }


def test_missing_script_asset_preserves_prior_report_and_history(
    monkeypatch, tmp_path, capsys
) -> None:
    from workflow_dashboard import dashboard_assets

    args = _run_args(tmp_path)
    assert cli.run_command(args) == 0
    first_result = json.loads(capsys.readouterr().out)
    prior_html_path = Path(first_result["outputs"]["html"])
    prior_html_bytes = prior_html_path.read_bytes()
    prior_files = sorted(_output_files(args.output_dir))
    assert _snapshot_count(args.history_db) == 1

    # Point asset lookup at an empty directory so scripts/categories.js is missing.
    empty_pkg = tmp_path / "missing-assets-pkg"
    empty_pkg.mkdir()
    monkeypatch.setattr(dashboard_assets, "PACKAGE_ROOT", empty_pkg)

    assert cli.run_command(args) == 2
    error_output = capsys.readouterr().out
    assert json.loads(error_output)["error"]
    assert str(empty_pkg) not in error_output

    # Previous report files remain intact, staging dirs are cleaned up, and history is unchanged.
    assert prior_html_path.read_bytes() == prior_html_bytes
    assert sorted(_output_files(args.output_dir)) == prior_files
    assert not any(
        path.name.startswith(".workflow-run-") for path in args.output_dir.rglob("*")
    )
    assert _snapshot_count(args.history_db) == 1


def test_generation_from_different_working_directory_embeds_assets(
    monkeypatch, tmp_path
) -> None:
    fixture = Path("data/sample_api_response.json").resolve()
    foreign_cwd = tmp_path / "elsewhere"
    foreign_cwd.mkdir()
    monkeypatch.chdir(foreign_cwd)

    config = DashboardConfig(
        output_dir=tmp_path / "out",
        fixture_path=fixture,
        history_db_path=tmp_path / "history.sqlite",
    )
    rows = json.loads(fixture.read_text(encoding="utf-8"))["Item2"]
    result = generation.generate_dashboard(
        config,
        rows,
        _fixture_fetch_meta(len(rows)),
        source="fixture",
        generated_at=pd.Timestamp("2026-11-03T17:00:00Z"),
    )
    from workflow_dashboard.dashboard_assets import (
        SCRIPT_ASSETS,
        extract_script_bodies,
        load_script_asset,
    )

    html_text = Path(result["outputs"]["html"]).read_text(encoding="utf-8")
    script_bodies = extract_script_bodies(html_text)
    for rel_path in SCRIPT_ASSETS:
        assert script_bodies.count(load_script_asset(rel_path)) == 1
    assert "<script src=" not in html_text.lower()


@pytest.mark.parametrize("fault_kind", ["unexpected_key", "missing_first_key"])
def test_invalid_figure_inventory_fails_atomically_preserving_prior_exports_and_history(
    monkeypatch, tmp_path, capsys, fault_kind
) -> None:
    import plotly.graph_objects as go
    from workflow_dashboard import dashboard_html
    from workflow_dashboard.charts import embed

    args = _run_args(tmp_path)
    assert cli.run_command(args) == 0
    first_result = json.loads(capsys.readouterr().out)
    prior_bytes = {
        name: Path(path).read_bytes()
        for name, path in first_result["outputs"].items()
        if name != "history_db"
    }
    assert _snapshot_count(args.history_db) == 1

    # Inject faults into the original figure mapping BEFORE key projection/validation.
    original_builder = dashboard_html._build_report_figures
    if fault_kind == "unexpected_key":
        monkeypatch.setattr(
            dashboard_html,
            "_build_report_figures",
            lambda *a, **kw: {**original_builder(*a, **kw), "unexpected_chart": go.Figure()},
        )
    else:
        monkeypatch.setattr(
            dashboard_html,
            "_build_report_figures",
            lambda *a, **kw: {
                k: v for k, v in original_builder(*a, **kw).items() if k != embed.FIGURE_ORDER[0]
            },
        )

    assert cli.run_command(args) == 2
    error_output = capsys.readouterr().out
    assert json.loads(error_output)["error"]
    for name, expected_bytes in prior_bytes.items():
        assert Path(first_result["outputs"][name]).read_bytes() == expected_bytes
    assert not any(
        path.name.startswith(".workflow-run-") for path in args.output_dir.rglob("*")
    )
    assert _snapshot_count(args.history_db) == 1


@pytest.mark.parametrize(
    "omitted_asset",
    __import__(
        "workflow_dashboard.dashboard_assets", fromlist=["SCRIPT_ASSETS"]
    ).SCRIPT_ASSETS,
)
def test_isolated_omission_of_each_registered_script_preserves_prior_exports_and_history(
    monkeypatch, tmp_path, capsys, omitted_asset
) -> None:
    import shutil
    from workflow_dashboard import dashboard_assets

    args = _run_args(tmp_path)
    assert cli.run_command(args) == 0
    first_result = json.loads(capsys.readouterr().out)
    prior_bytes = {
        name: Path(path).read_bytes()
        for name, path in first_result["outputs"].items()
        if name != "history_db"
    }
    assert set(prior_bytes) == {"html", "csv", "excel"}
    assert _snapshot_count(args.history_db) == 1

    # Copy every registered asset EXCEPT omitted_asset into an isolated test package root.
    real_root = dashboard_assets.PACKAGE_ROOT
    pkg = tmp_path / "partial-pkg"
    for rel_path in dashboard_assets.SCRIPT_ASSETS:
        if rel_path == omitted_asset:
            continue
        dest = pkg / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(real_root / rel_path, dest)
    monkeypatch.setattr(dashboard_assets, "PACKAGE_ROOT", pkg)

    assert cli.run_command(args) == 2
    error_output = capsys.readouterr().out
    assert json.loads(error_output)["error"]
    assert str(pkg) not in error_output
    for name, expected_bytes in prior_bytes.items():
        assert Path(first_result["outputs"][name]).read_bytes() == expected_bytes
    assert not any(
        path.name.startswith(".workflow-run-") for path in args.output_dir.rglob("*")
    )
    assert _snapshot_count(args.history_db) == 1
