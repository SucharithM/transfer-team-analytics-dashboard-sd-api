import sqlite3
from dataclasses import replace

import pandas as pd
import pytest

from workflow_dashboard import __version__
from workflow_dashboard import history as history_module
from workflow_dashboard.analytics import build_analytics
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.history import (
    HISTORY_SCHEMA_VERSION,
    METRIC_DEFINITION_VERSION,
    HistorySchemaError,
    build_metric_definition,
    connect_history,
    load_history,
    store_snapshot,
)

from .test_analytics_cohorts import GENERATED_AT, sample_cases


@pytest.mark.parametrize("operation", ["store", "load", "store_failure", "load_failure"])
def test_history_connections_close_on_success_and_failure(monkeypatch, tmp_path, operation):
    db_path = tmp_path / "history.sqlite"
    analytics = _analytics()
    definition = _definition()
    store_snapshot(db_path, analytics, definition, source="fixture")
    connections = []
    original_connect = history_module.connect_history

    def track_connection(path):
        connection = original_connect(path)
        connections.append(connection)
        return connection

    monkeypatch.setattr(history_module, "connect_history", track_connection)

    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("synthetic failure")

    if operation == "store_failure":
        monkeypatch.setattr(history_module, "_store_metric_definition", fail)
    elif operation == "load_failure":
        monkeypatch.setattr(history_module.pd, "read_sql_query", fail)

    def perform():
        if operation.startswith("store"):
            store_snapshot(db_path, analytics, definition, source="fixture")
        else:
            load_history(db_path, source="fixture", definition_hash=definition.definition_hash)

    if operation.endswith("failure"):
        with pytest.raises(sqlite3.OperationalError):
            perform()
    else:
        perform()
    assert len(connections) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connections[0].execute("SELECT 1")


def _records_with_workflows(*workflow_names: str | None) -> pd.DataFrame:
    return pd.DataFrame({"workflow_name": workflow_names})


def _analytics(config: DashboardConfig | None = None):
    config = config or DashboardConfig()
    return build_analytics(
        sample_cases(),
        config=config,
        generated_at=GENERATED_AT,
    )


def _definition(
    config: DashboardConfig | None = None,
    *,
    source: str = "fixture",
    records: pd.DataFrame | None = None,
):
    config = config or DashboardConfig()
    return build_metric_definition(
        config,
        records if records is not None else _records_with_workflows("Workflow A"),
        source=source,
    )


def _create_legacy_history(db_path) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE snapshot_metrics (
                run_id TEXT PRIMARY KEY,
                generated_at TEXT NOT NULL,
                snapshot_date TEXT NOT NULL,
                source TEXT NOT NULL,
                process_name TEXT NOT NULL
            )
            """
        )


def test_definition_hash_is_canonical_and_ignores_unrelated_config(tmp_path) -> None:
    config = DashboardConfig(
        api_url="https://example.test/workflows",
        api_token="secret-one",
        status_filters=("NeedsReview", "Completed"),
        team_members=("Person B", "Person A"),
        terminal_steps=("end", "cancelled"),
        fixture_path=tmp_path / "first.json",
        workflow_filter=" Workflow A ",
    )
    reordered = replace(
        config,
        api_token="secret-two",
        api_take=500,
        api_concurrency=8,
        status_filters=tuple(reversed(config.status_filters)),
        team_members=("Different, Person",),
        terminal_steps=tuple(reversed(config.terminal_steps)),
        workflow_filter="workflow a",
        dashboard_title="Different title",
        output_dir=tmp_path / "other-output",
        fixture_path=tmp_path / "unused-for-api.json",
        request_timeout_seconds=99,
    )
    records = _records_with_workflows("Workflow B", None, "Workflow A")
    reordered_records = records.iloc[::-1].reset_index(drop=True)

    first = _definition(config, source="api", records=records)
    second = _definition(reordered, source="api", records=reordered_records)

    assert first.definition_hash == second.definition_hash
    assert first.definition_json == second.definition_json
    assert first.values["population"]["workflow_names"] == [
        "workflow a",
        "workflow b",
    ]
    assert first.values["population"]["includes_unnamed_workflow"] is True
    assert first.values["population"]["workflow_filter"] == "workflow a"
    assert "secret-one" not in first.definition_json
    assert "api_take" not in first.definition_json
    assert "api_concurrency" not in first.definition_json


@pytest.mark.parametrize(
    "changed_config",
    [
        DashboardConfig(api_url="https://different.test/workflows"),
        DashboardConfig(status_filters=("Other",)),
        DashboardConfig(backlog_age_days=14.0),
        DashboardConfig(terminal_steps=("finish",)),
        DashboardConfig(stale_idle_days=4),
        DashboardConfig(old_age_days=15),
        DashboardConfig(minimum_wait_completeness=1.0),
        DashboardConfig(minimum_idle_completeness=1.0),
        DashboardConfig(minimum_completion_completeness=1.0),
        DashboardConfig(workflow_filter="Workflow A"),
    ],
)
def test_relevant_config_changes_definition_hash(changed_config) -> None:
    baseline = _definition(DashboardConfig(), source="api")
    changed = _definition(changed_config, source="api")

    assert changed.definition_hash != baseline.definition_hash


def test_population_filter_and_metric_version_changes_definition_hash() -> None:
    config = DashboardConfig()
    baseline = _definition(config, records=_records_with_workflows("Workflow A"))
    changed_workflow = _definition(
        config, records=_records_with_workflows("Workflow B")
    )
    changed_filter = build_metric_definition(
        DashboardConfig(workflow_filter="Workflow A"),
        _records_with_workflows("Workflow A"),
        source="fixture",
    )
    changed_version = build_metric_definition(
        config,
        _records_with_workflows("Workflow A"),
        source="fixture",
        metric_definition_version=METRIC_DEFINITION_VERSION + 1,
    )

    assert len(
        {
            baseline.definition_hash,
            changed_workflow.definition_hash,
            changed_filter.definition_hash,
            changed_version.definition_hash,
        }
    ) == 4


def test_fixture_definition_ignores_api_status_filters(tmp_path) -> None:
    fixture_path = tmp_path / "records.json"
    baseline = _definition(
        DashboardConfig(fixture_path=fixture_path), source="fixture"
    )
    changed = _definition(
        DashboardConfig(
            fixture_path=fixture_path,
            status_filters=("CompletelyDifferent",),
        ),
        source="fixture",
    )

    assert changed.definition_hash == baseline.definition_hash


def test_unversioned_legacy_history_is_rejected(tmp_path) -> None:
    db_path = tmp_path / "history.sqlite"
    _create_legacy_history(db_path)

    with pytest.raises(HistorySchemaError, match="Archive or remove"):
        connect_history(db_path)

    with sqlite3.connect(db_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_metrics"
        ).fetchone()[0] == 0


def test_new_snapshot_round_trips_definition_and_all_open_case_submitters(
    tmp_path,
) -> None:
    db_path = tmp_path / "history.sqlite"
    analytics = _analytics()
    definition = _definition()

    first_run = store_snapshot(
        db_path, analytics, definition, source="fixture"
    )
    second_run = store_snapshot(
        db_path, analytics, definition, source="fixture"
    )
    snapshots, owners, monthly_completion = load_history(
        db_path,
        source="fixture",
        definition_hash=definition.definition_hash,
    )

    assert set(snapshots["run_id"]) == {first_run, second_run}
    assert set(snapshots["definition_hash"]) == {definition.definition_hash}
    assert set(snapshots["metric_definition_version"]) == {
        METRIC_DEFINITION_VERSION
    }
    assert set(snapshots["app_version"]) == {__version__}
    assert set(snapshots["idle_valid_count"]) == {5}
    assert set(snapshots["idle_total_count"]) == {5}
    assert set(snapshots["age_valid_count"]) == {4}
    assert set(snapshots["age_total_count"]) == {5}
    assert set(owners["run_id"]) == {first_run, second_run}
    assert set(owners["definition_hash"]) == {definition.definition_hash}
    expected_counts = analytics.chart_tables["owner_workload"].set_index("owner")["count"].to_dict()
    for run_id in (first_run, second_run):
        assert owners.loc[owners["run_id"].eq(run_id)].set_index("owner")["in_the_works_count"].to_dict() == expected_counts
    assert set(monthly_completion["run_id"]) == {first_run, second_run}
    assert set(monthly_completion["completion_valid_count"]) == {1}
    assert set(monthly_completion["completion_total_count"]) == {1}

    with sqlite3.connect(db_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == (
            HISTORY_SCHEMA_VERSION
        )
        assert HISTORY_SCHEMA_VERSION == 4
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute(
            "SELECT COUNT(*) FROM metric_definitions"
        ).fetchone()[0] == 1
        stored_json = connection.execute(
            "SELECT definition_json FROM metric_definitions"
        ).fetchone()[0]
        snapshot_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(snapshot_metrics)")
        }
        monthly_table_count = connection.execute(
            "SELECT COUNT(*) FROM monthly_completion_history"
        ).fetchone()[0]
    assert stored_json == definition.definition_json
    assert "process_name" not in snapshot_columns
    assert {"age_valid_count", "age_total_count"}.issubset(snapshot_columns)
    assert monthly_table_count == 2


def test_backlog_threshold_change_splits_identical_dataset(tmp_path) -> None:
    db_path = tmp_path / "history.sqlite"
    seven_day_config = DashboardConfig(backlog_age_days=7.0)
    fourteen_day_config = DashboardConfig(backlog_age_days=14.0)
    records = _records_with_workflows("Workflow A")
    seven_day_definition = _definition(
        seven_day_config, records=records
    )
    fourteen_day_definition = _definition(
        fourteen_day_config, records=records
    )

    seven_day_run = store_snapshot(
        db_path,
        _analytics(seven_day_config),
        seven_day_definition,
        source="fixture",
    )
    fourteen_day_run = store_snapshot(
        db_path,
        _analytics(fourteen_day_config),
        fourteen_day_definition,
        source="fixture",
    )

    seven_day_history, _, _ = load_history(
        db_path,
        source="fixture",
        definition_hash=seven_day_definition.definition_hash,
    )
    fourteen_day_history, _, _ = load_history(
        db_path,
        source="fixture",
        definition_hash=fourteen_day_definition.definition_hash,
    )

    assert set(seven_day_history["run_id"]) == {seven_day_run}
    assert seven_day_history.iloc[0]["backlog_count"] == 2
    assert set(fourteen_day_history["run_id"]) == {fourteen_day_run}
    assert fourteen_day_history.iloc[0]["backlog_count"] == 0


def test_api_history_still_requires_pagination_validation(tmp_path) -> None:
    db_path = tmp_path / "history.sqlite"
    definition = _definition(source="api")
    analytics = _analytics()

    store_snapshot(
        db_path,
        analytics,
        definition,
        source="api",
        pagination_validated=False,
    )
    valid_run = store_snapshot(
        db_path,
        analytics,
        definition,
        source="api",
        pagination_validated=True,
    )
    snapshots, owners, monthly_completion = load_history(
        db_path,
        source="api",
        definition_hash=definition.definition_hash,
    )

    assert set(snapshots["run_id"]) == {valid_run}
    assert set(owners["run_id"]) == {valid_run}
    assert set(monthly_completion["run_id"]) == {valid_run}


def test_v14_distinct_missing_series_preserves_v13_history_and_legacy_not_recorded(
    tmp_path,
) -> None:
    import hashlib
    import json
    import shutil
    from workflow_dashboard.history import MetricDefinition, prepare_snapshot, store_prepared_snapshot

    db_path = tmp_path / "history.sqlite"
    config = DashboardConfig()
    cases = sample_cases().copy()
    cases.loc[cases.index[0], "owner"] = "Missing Name Data"
    cases.loc[cases.index[1], "owner"] = None

    # Seed a historical v13 series with legacy "Not recorded" owner text.
    v14_def = build_metric_definition(config, cases, source="fixture")
    v13_payload = v14_def.values
    v13_payload["metric_definition_version"] = 13
    v13_payload["metrics"]["submitter_grouping"] = "individual_submitters_and_not_recorded"
    v13_json = json.dumps(v13_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    v13_def = MetricDefinition(
        metric_definition_version=13,
        definition_json=v13_json,
        definition_hash=hashlib.sha256(v13_json.encode("utf-8")).hexdigest(),
    )

    analytics = build_analytics(cases, config=config, generated_at=GENERATED_AT)
    v13_prepared = replace(
        prepare_snapshot(analytics, v13_def, source="fixture"),
        owner_counts=(("Not recorded", 2),),
    )
    store_prepared_snapshot(db_path, v13_prepared)

    # Work on a copy to verify non-destructive upgrade and rollback.
    upgraded_db = tmp_path / "history-copy.sqlite"
    shutil.copy2(db_path, upgraded_db)
    assert HISTORY_SCHEMA_VERSION == 4
    v14_run = store_snapshot(upgraded_db, analytics, v14_def, source="fixture")

    # Old v13 series stays intact and maps legacy "Not recorded" -> "Missing Name Data" without rewriting SQLite.
    old_snaps, old_owners, _ = load_history(
        upgraded_db, source="fixture", definition_hash=v13_def.definition_hash
    )
    assert set(old_snaps["run_id"]) == {v13_prepared.run_id}
    assert old_owners.set_index("owner")["in_the_works_count"].to_dict() == {
        "Missing Name Data": 2
    }

    # New v14 series stores both named literal and blank submitter cleanly without PK collision.
    new_snaps, new_owners, _ = load_history(
        upgraded_db, source="fixture", definition_hash=v14_def.definition_hash
    )
    assert set(new_snaps["run_id"]) == {v14_run}
    new_map = new_owners.set_index("owner")["in_the_works_count"].to_dict()
    assert new_map["Missing Name Data (named)"] == 1
    assert new_map["Missing Name Data"] == 1

    # Raw SQLite still preserves historical v13 rows untouched (no invented historical splits).
    with sqlite3.connect(upgraded_db) as conn:
        raw_old = conn.execute(
            "SELECT owner, in_the_works_count FROM owner_workload_history WHERE run_id = ?",
            (v13_prepared.run_id,),
        ).fetchall()
    assert raw_old == [("Not recorded", 2)]


def test_v15_isolates_earlier_v14_history_and_preserves_rollback(tmp_path) -> None:
    import hashlib
    import json
    import shutil
    from openpyxl import load_workbook
    from workflow_dashboard.dashboard_content import WORKBOOK
    from workflow_dashboard.generation import generate_dashboard
    from workflow_dashboard.history import MetricDefinition, prepare_snapshot, store_prepared_snapshot
    from workflow_dashboard.normalization import normalize_records

    def _rec(pkg_id: str, owner: object) -> dict[str, object]:
        return {
            "packageID": pkg_id,
            "workflowName": "Transfer Credit",
            "itemLabel": f"No-Rule Transcript Evaluation | {pkg_id} | U",
            "stepName": "Transcript Evaluator",
            "status": "InProgress",
            "submittedBy": owner,
            "submissionDate": "2026-10-01T12:00:00Z",
            "lastActivityDate": "2026-10-02T12:00:00Z",
        }

    records = [
        _rec("m1", "Missing Name Data"),
        _rec("m2", "Missing Name Data"),
        _rec("m-named", "Missing Name Data (named)"),
        _rec("m-blank", ""),
        _rec("m-not-rec", "Not recorded"),
    ]
    fixture_path = tmp_path / "fixture.json"
    db_path = tmp_path / "prior-v14-history.sqlite"
    config = DashboardConfig(
        output_dir=tmp_path / "out",
        history_db_path=db_path,
        fixture_path=fixture_path,
    )
    df = normalize_records(records, config)

    v15_def = build_metric_definition(config, df, source="fixture")
    assert v15_def.metric_definition_version == 15

    # Seed an earlier pre-release v14 snapshot whose population-dependent collision
    # labels assigned opposite meanings to (named) and (named 2).
    prior_v14_payload = v15_def.values
    prior_v14_payload["metric_definition_version"] = 14
    prior_v14_payload["metrics"]["submitter_grouping"] = "individual_submitters_and_distinct_missing"
    prior_v14_json = json.dumps(
        prior_v14_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    prior_v14_def = MetricDefinition(
        metric_definition_version=14,
        definition_json=prior_v14_json,
        definition_hash=hashlib.sha256(prior_v14_json.encode("utf-8")).hexdigest(),
    )
    assert prior_v14_def.definition_hash != v15_def.definition_hash

    prior_analytics = build_analytics(
        df, config=config, generated_at=pd.Timestamp("2026-10-10T15:00:00Z")
    )
    prior_v14_owners = (
        ("Missing Name Data", 1),
        ("Missing Name Data (named)", 1),
        ("Missing Name Data (named 2)", 2),
        ("Not recorded", 1),
    )
    prior_v14_prepared = replace(
        prepare_snapshot(prior_analytics, prior_v14_def, source="fixture"),
        owner_counts=prior_v14_owners,
    )
    store_prepared_snapshot(db_path, prior_v14_prepared)

    # Upgrade on a copy with identical input on the next day.
    upgraded_db = tmp_path / "upgraded-history.sqlite"
    shutil.copy2(db_path, upgraded_db)
    upgraded_config = replace(config, history_db_path=upgraded_db)
    result = generate_dashboard(
        upgraded_config,
        records,
        {"pagination_validated": True, "pages_fetched": 1, "records_fetched": len(records)},
        source="fixture",
        generated_at=pd.Timestamp("2026-10-11T15:00:00Z"),
    )

    # The v15 workbook Owner History must ONLY include the new v15 series (no mixed v14 rows).
    wb = load_workbook(result["outputs"]["excel"], data_only=True)
    ws = wb[WORKBOOK.sheet_names["owner_history"]]
    headers = list(next(ws.iter_rows(values_only=True)))
    date_idx = headers.index("snapshot_date")
    owner_idx = headers.index("owner")
    count_idx = headers.index("in_the_works_count")
    by_date: dict[str, dict[str, int]] = {}
    for row in list(ws.iter_rows(values_only=True))[1:]:
        if row[date_idx] is None:
            continue
        by_date.setdefault(str(row[date_idx])[:10], {})[str(row[owner_idx])] = int(row[count_idx])
    assert by_date == {
        "2026-10-11": {
            "Missing Name Data": 1,
            "Missing Name Data (named)": 2,
            "Missing Name Data (named 2)": 1,
            "Not recorded": 1,
        }
    }

    # Rollback check: prior v14 history stays completely intact in SQLite and still loads
    # under its own definition hash without rewriting or translating literal "Not recorded".
    old_snaps, old_owners, _ = load_history(
        upgraded_db, source="fixture", definition_hash=prior_v14_def.definition_hash
    )
    assert set(old_snaps["run_id"]) == {prior_v14_prepared.run_id}
    assert old_owners.set_index("owner")["in_the_works_count"].to_dict() == dict(prior_v14_owners)

    with sqlite3.connect(upgraded_db) as conn:
        raw_prior = conn.execute(
            "SELECT owner, in_the_works_count FROM owner_workload_history WHERE run_id = ? ORDER BY owner",
            (prior_v14_prepared.run_id,),
        ).fetchall()
    assert raw_prior == sorted(prior_v14_owners)


def test_store_prepared_snapshots_matches_sequential_writes(tmp_path) -> None:
    from workflow_dashboard.history import (
        prepare_snapshot,
        store_prepared_snapshot,
        store_prepared_snapshots,
    )

    config = DashboardConfig()
    definition = _definition(config)
    day_one = build_analytics(sample_cases(), config=config, generated_at=GENERATED_AT)
    day_two = build_analytics(
        sample_cases(),
        config=config,
        generated_at=GENERATED_AT + pd.Timedelta(days=1),
    )
    prepared = (
        prepare_snapshot(day_one, definition, source="fixture"),
        prepare_snapshot(day_one, definition, source="fixture"),
        prepare_snapshot(day_two, definition, source="fixture"),
    )

    sequential_db = tmp_path / "sequential.sqlite"
    batch_db = tmp_path / "batch.sqlite"
    for item in prepared:
        store_prepared_snapshot(sequential_db, item)
    store_prepared_snapshots(batch_db, prepared)

    seq_tables = load_history(
        sequential_db, source="fixture", definition_hash=definition.definition_hash
    )
    batch_tables = load_history(
        batch_db, source="fixture", definition_hash=definition.definition_hash
    )
    for seq_df, batch_df in zip(seq_tables, batch_tables, strict=True):
        pd.testing.assert_frame_equal(batch_df, seq_df)
    assert len(batch_tables[0]) == 3


def test_store_prepared_snapshots_empty_batch_is_noop(tmp_path) -> None:
    from workflow_dashboard.history import store_prepared_snapshots

    absent_db = tmp_path / "absent.sqlite"
    store_prepared_snapshots(absent_db, ())
    assert not absent_db.exists()


@pytest.mark.parametrize("failure_mode", ["duplicate_run_id", "definition_hash_mismatch"])
def test_store_prepared_snapshots_rolls_back_entire_batch_on_failure(
    tmp_path, failure_mode
) -> None:
    from workflow_dashboard.history import (
        MetricDefinition,
        prepare_snapshot,
        store_prepared_snapshots,
    )

    config = DashboardConfig()
    definition = _definition(config)
    analytics = _analytics(config)
    first = prepare_snapshot(analytics, definition, source="fixture")
    if failure_mode == "duplicate_run_id":
        second = replace(
            prepare_snapshot(analytics, definition, source="fixture"),
            run_id=first.run_id,
        )
        expected_error = sqlite3.IntegrityError
    else:
        conflicting_definition = MetricDefinition(
            metric_definition_version=definition.metric_definition_version,
            definition_json='{"conflict":true}',
            definition_hash=definition.definition_hash,
        )
        second = replace(
            prepare_snapshot(analytics, definition, source="fixture"),
            metric_definition=conflicting_definition,
        )
        expected_error = HistorySchemaError

    db_path = tmp_path / "atomic.sqlite"
    with pytest.raises(expected_error):
        store_prepared_snapshots(db_path, (first, second))

    snapshots, owners, monthly_completion = load_history(
        db_path, source="fixture", definition_hash=definition.definition_hash
    )
    assert snapshots.empty
    assert owners.empty
    assert monthly_completion.empty
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM metric_definitions").fetchone()[0] == 0
