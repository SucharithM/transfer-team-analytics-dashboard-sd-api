"""Staff inventory must reconcile while preserving meaningful submitter groups."""
import math
from dataclasses import replace

import pandas as pd

from workflow_dashboard import theme

from workflow_dashboard.analytics import (
    _submitted_by_date_activity,
    _submitter_counts,
    _submitter_names,
    build_analytics,
)
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.dashboard_content import action_bucket_labels
from workflow_dashboard.charts.common import category_color as _category_color
from workflow_dashboard.charts.workload import workload_bar_chart as _workload_bar_chart
from workflow_dashboard.charts.risk import (
    age_idle_action_matrix_chart as _age_idle_action_matrix_chart,
)
from workflow_dashboard.history import (
    build_metric_definition,
    load_history,
    prepare_snapshot,
    store_prepared_snapshot,
    store_snapshot,
)
from .test_analytics_cohorts import GENERATED_AT, sample_cases


def test_submitter_counts_keep_all_names_and_group_spelling_variants_and_missing():
    df = pd.DataFrame({'owner': [' Team, Member ', 'team,  member', 'Outside A',
                                 'Outside B', None, '', '   ', pd.NA]})
    table = _submitter_counts(_submitter_names(df))
    assert table.set_index('owner')['count'].to_dict() == {
        'Team, Member': 2, 'Outside A': 1, 'Outside B': 1, 'Missing Name Data': 4}
    assert table['count'].sum() == len(df)
    assert _submitter_counts(_submitter_names(df.drop(columns='owner'))).set_index('owner')['count'].to_dict() == {
        'Missing Name Data': 8}


def test_dated_staff_groups_include_only_observed_eligible_pairs():
    date = GENERATED_AT - pd.Timedelta(days=1)
    df = pd.DataFrame({'owner': ['Team', 'Outside', None, 'Missing Date', 'Future Date'],
                       'submitted_at': [date, date - pd.Timedelta(days=1), date,
                                        pd.NaT, GENERATED_AT + pd.Timedelta(days=1)]})
    table = _submitted_by_date_activity(df, _submitter_names(df), GENERATED_AT)
    assert table.groupby('owner')['count'].sum().to_dict() == {
        'Team': 1, 'Outside': 1, 'Missing Name Data': 1}
    assert table['count'].sum() == 3
    assert table['count'].eq(0).sum() == 0
    assert len(table) == 3


def test_missing_submitter_color_is_fixed_and_named_submitters_get_colors():
    order = DashboardConfig().team_members
    assert _category_color('Missing Name Data', 'staff', category_order=order) == theme.value("staff-missing")
    table = _submitter_counts(_submitter_names(pd.DataFrame({'owner': ['External', None, order[0]]})))
    chart = _workload_bar_chart(table, 'owner', 'count', 'Staff', color_dimension='staff_uniform', category_order=order)
    labels = [label.replace('<br>', ' ') for label in chart.data[0].y]
    colors = dict(zip(labels, chart.data[0].marker.color))
    named_labels = [label for label in labels if label != 'Missing Name Data']
    assert [colors[label] for label in named_labels] == list(
        theme.generate_shades(theme.value("workload-staff"), len(named_labels))
    )
    assert colors['Missing Name Data'] == theme.value("workload-staff-missing")
    assert sum(chart.data[0].x) == 3


def test_new_staff_definition_round_trips_groups_without_mixing_old_series(tmp_path):
    df = sample_cases()
    df.loc[df.index[0], 'owner'] = None
    config = DashboardConfig()
    analytics = build_analytics(df, config=config, generated_at=GENERATED_AT)
    definition = build_metric_definition(config, df, source='fixture')
    assert definition.metric_definition_version == 15
    assert definition.values['metrics']['submitter_grouping'] == 'individual_submitters_and_stable_distinct_missing'
    db = tmp_path / 'history.sqlite'
    store_snapshot(db, analytics, definition, source='fixture')
    _, owners, _ = load_history(db, source='fixture', definition_hash=definition.definition_hash)
    assert {'Outside, Person', 'Missing Name Data'}.issubset(set(owners.owner))
    assert owners.in_the_works_count.sum() == len(analytics.in_the_works)
    old_hash = build_metric_definition(config, df, source='fixture', metric_definition_version=11).definition_hash
    old_history, _, _ = load_history(db, source='fixture', definition_hash=old_hash)
    assert old_history.empty


def test_earlier_missing_name_labels_keep_the_same_history_series(tmp_path):
    import hashlib
    import json
    from workflow_dashboard.history import MetricDefinition

    df = sample_cases()
    df.loc[df.index[0], 'owner'] = None
    config = DashboardConfig()
    analytics = build_analytics(df, config=config, generated_at=GENERATED_AT)
    v14_def = build_metric_definition(config, df, source='fixture')
    v13_payload = v14_def.values
    v13_payload['metric_definition_version'] = 13
    v13_payload['metrics']['submitter_grouping'] = 'individual_submitters_and_not_recorded'
    v13_json = json.dumps(v13_payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    v13_def = MetricDefinition(
        metric_definition_version=13,
        definition_json=v13_json,
        definition_hash=hashlib.sha256(v13_json.encode('utf-8')).hexdigest(),
    )
    prepared = prepare_snapshot(analytics, v13_def, source='fixture')
    earlier = replace(prepared, owner_counts=(("Not recorded", 1),))
    db = tmp_path / 'history.sqlite'
    store_prepared_snapshot(db, earlier)
    current = store_snapshot(db, analytics, v13_def, source='fixture')

    snapshots, owners, _ = load_history(db, source='fixture', definition_hash=v13_def.definition_hash)
    assert set(snapshots.run_id) == {prepared.run_id, current}
    missing = owners.loc[owners.owner.eq('Missing Name Data')]
    assert set(missing.run_id) == {prepared.run_id, current}
    assert missing.in_the_works_count.tolist() == [1, 1]
    assert 'Not recorded' not in set(owners.owner)


def test_v14_literal_not_recorded_submitter_stays_distinct_across_subsequent_exports(tmp_path):
    import sqlite3
    from openpyxl import load_workbook
    from workflow_dashboard.dashboard_content import WORKBOOK
    from workflow_dashboard.generation import generate_dashboard

    raw_records = [
        {
            "packageID": "nr-1",
            "workflowName": "Transfer Credit",
            "itemLabel": "No-Rule Transcript Evaluation | Literal NR 1 | U",
            "stepName": "Transcript Evaluator",
            "status": "InProgress",
            "submittedBy": "Not recorded",
            "submissionDate": "2026-10-01T12:00:00Z",
            "lastActivityDate": "2026-10-02T12:00:00Z",
        },
        {
            "packageID": "nr-2",
            "workflowName": "Transfer Credit",
            "itemLabel": "No-Rule Transcript Evaluation | Literal NR 2 | U",
            "stepName": "Transcript Evaluator",
            "status": "InProgress",
            "submittedBy": "Not recorded",
            "submissionDate": "2026-10-01T13:00:00Z",
            "lastActivityDate": "2026-10-02T13:00:00Z",
        },
        {
            "packageID": "blank-1",
            "workflowName": "Transfer Credit",
            "itemLabel": "No-Rule Transcript Evaluation | Blank | U",
            "stepName": "Transcript Evaluator",
            "status": "InProgress",
            "submittedBy": "",
            "submissionDate": "2026-10-01T14:00:00Z",
            "lastActivityDate": "2026-10-02T14:00:00Z",
        },
    ]
    db_path = tmp_path / "history.sqlite"
    config = DashboardConfig(output_dir=tmp_path / "out", history_db_path=db_path)
    meta = {"pagination_validated": True, "pages_fetched": 1, "records_fetched": len(raw_records)}

    first = generate_dashboard(
        config,
        raw_records,
        meta,
        source="fixture",
        generated_at=pd.Timestamp("2026-10-10T15:00:00Z"),
    )
    second = generate_dashboard(
        config,
        raw_records,
        meta,
        source="fixture",
        generated_at=pd.Timestamp("2026-10-11T15:00:00Z"),
    )

    # Verify SQLite keeps both rows distinct without translating "Not recorded" under v14.
    with sqlite3.connect(db_path) as conn:
        stored = conn.execute(
            "SELECT owner, in_the_works_count FROM owner_workload_history ORDER BY generated_at, owner"
        ).fetchall()
    assert stored == [
        ("Missing Name Data", 1),
        ("Not recorded", 2),
        ("Missing Name Data", 1),
        ("Not recorded", 2),
    ]

    # Verify the second workbook (which reloads run 1 from SQLite) keeps both owners separate in both runs.
    wb = load_workbook(second["outputs"]["excel"], data_only=True)
    ws = wb[WORKBOOK.sheet_names["owner_history"]]
    headers = [cell for cell in next(ws.iter_rows(values_only=True))]
    owner_idx = headers.index("owner")
    count_idx = headers.index("in_the_works_count")
    run_idx = headers.index("run_id")
    by_run: dict[str, list[tuple[str, int]]] = {}
    for row in list(ws.iter_rows(values_only=True))[1:]:
        if row[run_idx] is None:
            continue
        by_run.setdefault(str(row[run_idx]), []).append((str(row[owner_idx]), int(row[count_idx])))
    assert len(by_run) == 2
    for entries in by_run.values():
        assert sorted(entries) == [("Missing Name Data", 1), ("Not recorded", 2)]
    assert first["outputs"]["excel"] != second["outputs"]["excel"]


def test_action_day_labels_match_nondefault_threshold_in_plot_and_hover():
    analytics = build_analytics(
        sample_cases(),
        config=DashboardConfig(backlog_age_days=8, stale_idle_days=4, old_age_days=16),
        generated_at=GENERATED_AT,
    )
    chart = _age_idle_action_matrix_chart(analytics.chart_tables['age_idle_action_matrix'])
    labels = action_bucket_labels(8)
    assert labels['young_active'] == 'Up to 8 days · Active'
    assert labels['backlog_stale'] == 'Over 8 days · Idle'
    annotations = [a.text for a in chart.layout.annotations]
    assert "Backlog >8 days" in annotations
    assert "Idle ≥4 days" in annotations
    assert "16-day age reference" in annotations
    priority_region, = [shape for shape in chart.layout.shapes if shape.type == "rect"]
    assert priority_region.x0 == math.sqrt(8)
    assert priority_region.y0 == math.sqrt(4)
    from workflow_dashboard.dashboard_sections import (
        age_idle_action_matrix_card as _age_idle_action_matrix_card,
    )
    card = _age_idle_action_matrix_card('', analytics.chart_tables['age_idle_action_matrix'])
    assert 'Up to 8 days · Active' in card
    assert 'Over 8 days · Idle' in card
    for trace in chart.data:
        for row in trace.customdata:
            assert row[6] == labels[row[5]]


def test_submitter_identity_aligns_observations_and_drilldown_without_mutating_frames(tmp_path):
    import json
    import re
    from workflow_dashboard.dashboard_html import render_dashboard

    cases = pd.DataFrame(
        [
            # Canonical spelling "Alex Smith" occurs ONLY on a completed case.
            {
                "record_id": "done-alex",
                "item_label": "No-Rule Transcript Evaluation | Done | U",
                "step_name": "End",
                "status": "Completed",
                "is_terminal": True,
                "owner": "Alex Smith",
                "submitted_at": GENERATED_AT - pd.Timedelta(days=30),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=10),
                "age_days": 20.0,
                "idle_days": 10.0,
            },
            {
                "record_id": "open-alex-1",
                "item_label": "No-Rule Transcript Evaluation | Open 1 | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": "  alex   smith ",
                "submitted_at": GENERATED_AT - pd.Timedelta(days=20),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=5),
                "age_days": 20.0,
                "idle_days": 5.0,
            },
            {
                "record_id": "open-alex-2",
                "item_label": "No-Rule Transcript Evaluation | Open 2 | U",
                "step_name": "Transcript Evaluator",
                "status": "NeedsReview",
                "is_terminal": False,
                "owner": "alex  smith",
                "submitted_at": GENERATED_AT - pd.Timedelta(days=18),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=4),
                "age_days": 18.0,
                "idle_days": 4.0,
            },
            {
                "record_id": "open-other",
                "item_label": "No-Rule Transcript Evaluation | Distinct | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": "Alex Smithe",
                "submitted_at": GENERATED_AT - pd.Timedelta(days=16),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=4),
                "age_days": 16.0,
                "idle_days": 4.0,
            },
            {
                "record_id": "open-blank",
                "item_label": "No-Rule Transcript Evaluation | Blank | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": "   ",
                "submitted_at": GENERATED_AT - pd.Timedelta(days=15),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=4),
                "age_days": 15.0,
                "idle_days": 4.0,
            },
        ]
    )
    original_cases = cases.copy(deep=True)
    analytics = build_analytics(cases, config=DashboardConfig(), generated_at=GENERATED_AT)
    original_exceptions = analytics.exceptions.copy(deep=True)

    markup = render_dashboard(
        df=cases,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / "aligned-submitters.html",
    ).read_text(encoding="utf-8")

    # Source and audit frames must remain untouched.
    pd.testing.assert_frame_equal(cases, original_cases)
    pd.testing.assert_frame_equal(analytics.exceptions, original_exceptions)
    assert set(analytics.exceptions["owner"].dropna()) == {
        "  alex   smith ",
        "alex  smith",
        "Alex Smithe",
        "   ",
    }

    # Submitter dropdown has one canonical Alex Smith option plus distinct and missing groups.
    owner_select = re.search(r'<select id="observation-owner">(.*?)</select>', markup, re.DOTALL)
    assert owner_select is not None
    options = re.findall(r'<option value="([^"]*)">', owner_select.group(1))
    assert options == ["", "Alex Smith", "Alex Smithe", "Missing Name Data"]

    # Both open variants carry the canonical data-owner and data-sort-owner attributes.
    assert markup.count('data-owner="Alex Smith"') == 2
    assert markup.count('data-sort-owner="Alex Smith"') == 2
    assert 'data-owner="alex' not in markup

    # Staff drilldown JSON uses the same canonical owner for both open cases.
    staff_payload = json.loads(
        markup.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    )
    alex_rows = [row["record_id"] for row in staff_payload if row["owner"] == "Alex Smith"]
    assert sorted(alex_rows) == ["open-alex-1", "open-alex-2"]


def test_owner_workload_chart_and_disclosure_pin_missing_names_last():
    import re
    from workflow_dashboard.dashboard_data import chart_data

    cases = pd.DataFrame(
        [
            {
                "record_id": f"case-{idx}",
                "item_label": f"No-Rule Transcript Evaluation | S{idx} | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": owner,
                "submitted_at": GENERATED_AT - pd.Timedelta(days=10 + idx),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=2),
                "age_days": float(10 + idx),
                "idle_days": 2.0,
            }
            for idx, owner in enumerate(
                [None, "", "   ", "Alex Smith", "alex  smith", "Morgan Lee"]
            )
        ]
    )
    analytics = build_analytics(cases, config=DashboardConfig(), generated_at=GENERATED_AT)
    chart = _workload_bar_chart(
        analytics.chart_tables["owner_workload"],
        "owner",
        "count",
        "Open cases by submitter",
        color_dimension="staff_uniform",
        category_order=analytics.team_members,
    )
    labels = [label.replace("<br>", " ") for label in chart.data[0].y]
    assert labels == ["Alex Smith", "Morgan Lee", "Missing Name Data"]
    assert list(chart.data[0].x) == [2, 1, 3]
    assert list(chart.data[0].text) == ["2 · 33.3%", "1 · 16.7%", "3 · 50.0%"]

    disclosure = chart_data("owner_workload", "Open cases by submitter", analytics)
    rows = re.findall(r"<tr[^>]*><td>([^<]+)</td><td>([^<]+)</td></tr>", disclosure)
    assert rows == [("Alex Smith", "2"), ("Morgan Lee", "1"), ("Missing Name Data", "3")]


def test_capitalized_missing_name_literal_stays_separate_from_blank_in_analytics_exports_and_html(
    tmp_path,
):
    import re
    from openpyxl import load_workbook
    from workflow_dashboard.dashboard_html import render_dashboard
    from workflow_dashboard.excel_export import export_workbook

    cases = pd.DataFrame(
        [
            {
                "record_id": "literal-cap",
                "item_label": "No-Rule Transcript Evaluation | Literal | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": "MISSING NAME DATA",
                "submitted_at": GENERATED_AT - pd.Timedelta(days=12),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=4),
                "age_days": 12.0,
                "idle_days": 4.0,
            },
            {
                "record_id": "blank-owner",
                "item_label": "No-Rule Transcript Evaluation | Blank | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": None,
                "submitted_at": GENERATED_AT - pd.Timedelta(days=10),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=4),
                "age_days": 10.0,
                "idle_days": 4.0,
            },
        ]
    )
    assert _submitter_counts(_submitter_names(cases)).set_index("owner")["count"].to_dict() == {
        "Missing Name Data (named)": 1,
        "Missing Name Data": 1,
    }

    config = DashboardConfig()
    analytics = build_analytics(cases, config=config, generated_at=GENERATED_AT)
    assert analytics.chart_tables["submitted_by_workload"].set_index("owner")["count"].to_dict() == {
        "Missing Name Data (named)": 1,
        "Missing Name Data": 1,
    }
    assert analytics.chart_tables["owner_workload"].set_index("owner")["count"].to_dict() == {
        "Missing Name Data (named)": 1,
        "Missing Name Data": 1,
    }

    # SQLite owner_history preserves both groups separately.
    definition = build_metric_definition(config, cases, source="fixture")
    db = tmp_path / "history.sqlite"
    store_snapshot(db, analytics, definition, source="fixture")
    _, owners, _ = load_history(db, source="fixture", definition_hash=definition.definition_hash)
    assert owners.set_index("owner")["in_the_works_count"].to_dict() == {
        "Missing Name Data (named)": 1,
        "Missing Name Data": 1,
    }

    # Excel Submitted By Activity sheet preserves both groups separately.
    from workflow_dashboard.dashboard_content import WORKBOOK

    workbook_path = export_workbook(
        df=cases,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=owners,
        output_path=tmp_path / "audit.xlsx",
    )
    wb = load_workbook(workbook_path, data_only=True)
    ws = wb[WORKBOOK.sheet_names["submitted_by_activity"]]
    excel_owners = {row[0]: row[1] for row in list(ws.iter_rows(values_only=True))[1:] if row[0]}
    assert excel_owners == {"Missing Name Data (named)": 1, "Missing Name Data": 1}

    # HTML keeps both groups separate and counts only the non-blank literal as a named submitter.
    markup = render_dashboard(
        df=cases,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=owners,
        output_path=tmp_path / "literal-vs-blank.html",
    ).read_text(encoding="utf-8")
    owner_select = re.search(r'<select id="observation-owner">(.*?)</select>', markup, re.DOTALL)
    assert owner_select is not None
    options = re.findall(r'<option value="([^"]*)">', owner_select.group(1))
    assert options == ["", "Missing Name Data (named)", "Missing Name Data"]
    assert "1 named submitter · 2 cases" in markup
    assert "2 submissions · 1 active named submitter" in markup

    # Chart tooltip backlog counts must reconcile with drilldown backlog counts for both groups.
    import json
    from workflow_dashboard.dashboard_html import _plot_components

    staff_payload = json.loads(
        markup.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    )
    drilldown_backlog = {
        owner: sum(1 for row in staff_payload if row["owner"] == owner and row["is_backlog"])
        for owner in ("Missing Name Data (named)", "Missing Name Data")
    }
    assert drilldown_backlog == {"Missing Name Data (named)": 1, "Missing Name Data": 1}

    divs, _ = _plot_components(analytics, pd.DataFrame())
    workload_div = divs["submitted_by_workload"]
    # customdata entries: [owner, total, open, completed, backlog, share]
    assert '["Missing Name Data (named)","1","1","0","1","50.0%"]' in workload_div
    assert '["Missing Name Data","1","1","0","1","50.0%"]' in workload_div


def test_input_contract_preserves_literal_missing_phrase_as_nonblank_text():
    from workflow_dashboard.normalization import normalize_records

    raw_records = [
        {"packageID": "p-exact", "submittedBy": "Missing Name Data", "stepName": "Review"},
        {"packageID": "p-upper", "submittedBy": "MISSING NAME DATA", "stepName": "Review"},
        {"packageID": "p-padded", "submittedBy": "  Missing  Name  Data  ", "stepName": "Review"},
        {"packageID": "p-disamb", "submittedBy": "Missing Name Data (named)", "stepName": "Review"},
        {"packageID": "p-none", "submittedBy": None, "stepName": "Review"},
        {"packageID": "p-blank", "submittedBy": "   ", "stepName": "Review"},
        {"packageID": "p-null", "submittedBy": "null", "stepName": "Review"},
    ]
    df = normalize_records(raw_records, DashboardConfig(), generated_at=GENERATED_AT)
    by_id = df.set_index("record_id")["owner"].to_dict()
    assert by_id["p-exact"] == "Missing Name Data"
    assert by_id["p-upper"] == "MISSING NAME DATA"
    assert by_id["p-padded"] == "Missing  Name  Data"
    assert by_id["p-disamb"] == "Missing Name Data (named)"
    assert pd.isna(by_id["p-none"])
    assert pd.isna(by_id["p-blank"])
    assert pd.isna(by_id["p-null"])


def test_shared_normalization_and_ordering_preserve_shuffled_nonconsecutive_indexes():
    from workflow_dashboard.dashboard_views import ordered_submitters, sort_staff_counts

    rows = [
        {"owner": "  alex   smith ", "count": 2},
        {"owner": "Alex Smith", "count": 2},
        {"owner": "Morgan Lee", "count": 2},
        {"owner": "Zed Zero", "count": 0},
        {"owner": None, "count": 5},
    ]
    df_a = pd.DataFrame(rows, index=[10, 42, 7, 99, 3])
    df_b = df_a.iloc[::-1].copy()
    names_a = _submitter_names(df_a)
    names_b = _submitter_names(df_b)
    assert names_a.loc[10] == names_a.loc[42] == "Alex Smith"
    assert names_b.loc[10] == names_b.loc[42] == "Alex Smith"
    assert names_a.loc[3] == "Missing Name Data"

    counts = pd.DataFrame(
        {
            "owner": ["Missing Name Data", "Morgan Lee", "Alex Smith", "Zed Zero"],
            "count": [50, 2, 2, 0],
        },
        index=[8, 3, 1, 9],
    )
    expected_order = ["Alex Smith", "Morgan Lee", "Zed Zero", "Missing Name Data"]
    assert ordered_submitters(counts) == expected_order
    assert sort_staff_counts(counts)["owner"].tolist() == expected_order
    chart = _workload_bar_chart(counts, "owner", "count", "Staff", color_dimension="staff_uniform")
    assert [label.replace("<br>", " ") for label in chart.data[0].y] == expected_order


def test_exact_missing_name_literal_and_disambiguated_collision_reconcile_across_all_outputs(
    tmp_path,
):
    import json
    import re
    from openpyxl import load_workbook
    from workflow_dashboard.charts.common import category_colors
    from workflow_dashboard.dashboard_content import WORKBOOK
    from workflow_dashboard.dashboard_html import render_dashboard
    from workflow_dashboard.excel_export import export_workbook

    # 1. Minimum fixture: literal "Missing Name Data" + blank -> 2 groups, 1 named submitter, 2 cases.
    minimal = pd.DataFrame(
        [
            {
                "record_id": "lit-1",
                "item_label": "No-Rule Transcript Evaluation | Lit | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": "Missing Name Data",
                "submitted_at": GENERATED_AT - pd.Timedelta(days=10),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=2),
                "age_days": 10.0,
                "idle_days": 2.0,
            },
            {
                "record_id": "blank-1",
                "item_label": "No-Rule Transcript Evaluation | Blank | U",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": None,
                "submitted_at": GENERATED_AT - pd.Timedelta(days=9),
                "last_activity_at": GENERATED_AT - pd.Timedelta(days=2),
                "age_days": 9.0,
                "idle_days": 2.0,
            },
        ]
    )
    min_counts = _submitter_counts(_submitter_names(minimal)).set_index("owner")["count"].to_dict()
    assert len(min_counts) == 2
    assert sum(min_counts.values()) == 2
    assert min_counts["Missing Name Data"] == 1
    assert min_counts["Missing Name Data (named)"] == 1

    # 2. Full fixture: exact literal + padded + completed-only spelling + literal disambiguated name
    #    + near-match + blank, on a shuffled nonconsecutive index.
    rows = [
        # Completed-only canonical spelling "Missing Name Data" folds with open lowercase/padded variants.
        {
            "record_id": "done-lit",
            "item_label": "No-Rule Transcript Evaluation | Done Lit | U",
            "step_name": "End",
            "status": "Completed",
            "is_terminal": True,
            "owner": "Missing Name Data",
            "submitted_at": GENERATED_AT - pd.Timedelta(days=20),
            "last_activity_at": GENERATED_AT - pd.Timedelta(days=5),
            "age_days": 15.0,
            "idle_days": 5.0,
        },
        {
            "record_id": "open-lit-pad",
            "item_label": "No-Rule Transcript Evaluation | Open Lit | U",
            "step_name": "Transcript Evaluator",
            "status": "InProgress",
            "is_terminal": False,
            "owner": "  missing   name  data ",
            "submitted_at": GENERATED_AT - pd.Timedelta(days=12),
            "last_activity_at": GENERATED_AT - pd.Timedelta(days=4),
            "age_days": 12.0,
            "idle_days": 4.0,
        },
        # A real submitter whose literal name matches the first disambiguated label!
        {
            "record_id": "open-disamb-literal",
            "item_label": "No-Rule Transcript Evaluation | Disamb | U",
            "step_name": "Transcript Evaluator",
            "status": "InProgress",
            "is_terminal": False,
            "owner": "Missing Name Data (named)",
            "submitted_at": GENERATED_AT - pd.Timedelta(days=11),
            "last_activity_at": GENERATED_AT - pd.Timedelta(days=3),
            "age_days": 11.0,
            "idle_days": 3.0,
        },
        # Unrelated near-match stays untouched.
        {
            "record_id": "open-near-match",
            "item_label": "No-Rule Transcript Evaluation | Near | U",
            "step_name": "Transcript Evaluator",
            "status": "InProgress",
            "is_terminal": False,
            "owner": "Missing Name Data Jr.",
            "submitted_at": GENERATED_AT - pd.Timedelta(days=4),
            "last_activity_at": GENERATED_AT - pd.Timedelta(days=1),
            "age_days": 4.0,
            "idle_days": 1.0,
        },
        # Truly blank submitter.
        {
            "record_id": "open-blank",
            "item_label": "No-Rule Transcript Evaluation | Blank | U",
            "step_name": "Transcript Evaluator",
            "status": "InProgress",
            "is_terminal": False,
            "owner": "   ",
            "submitted_at": GENERATED_AT - pd.Timedelta(days=10),
            "last_activity_at": GENERATED_AT - pd.Timedelta(days=2),
            "age_days": 10.0,
            "idle_days": 2.0,
        },
    ]
    cases = pd.DataFrame(rows, index=[50, 12, 99, 7, 31]).iloc[[3, 4, 0, 2, 1]]
    original_cases = cases.copy(deep=True)
    config = DashboardConfig()
    analytics = build_analytics(cases, config=config, generated_at=GENERATED_AT)

    # Raw input frame is never mutated.
    pd.testing.assert_frame_equal(cases, original_cases)

    # Reversible population-independent collision shift:
    # literal "Missing Name Data" always maps to "(named)", literal "(named)" always maps to "(named 2)",
    # near-match stays untouched, and blank maps exclusively to "Missing Name Data".
    expected_totals = {
        "Missing Name Data (named)": 2,
        "Missing Name Data (named 2)": 1,
        "Missing Name Data Jr.": 1,
        "Missing Name Data": 1,
    }
    assert (
        analytics.chart_tables["submitted_by_workload"]
        .set_index("owner")["count"]
        .to_dict()
        == expected_totals
    )
    assert (
        analytics.chart_tables["owner_workload"]
        .set_index("owner")["count"]
        .to_dict()
        == {
            "Missing Name Data (named)": 1,
            "Missing Name Data (named 2)": 1,
            "Missing Name Data Jr.": 1,
            "Missing Name Data": 1,
        }
    )

    # Colors: only exact "Missing Name Data" receives the missing neutral color.
    labels = list(expected_totals)
    colors = dict(zip(labels, category_colors(labels, "staff_uniform")))
    assert colors["Missing Name Data"] == theme.value("workload-staff-missing")
    for named_label in ("Missing Name Data (named)", "Missing Name Data (named 2)", "Missing Name Data Jr."):
        assert colors[named_label] != theme.value("workload-staff-missing")
    assert _category_color("MISSING NAME DATA", "staff") != theme.value("staff-missing")
    assert _category_color("Missing Name Data", "staff") == theme.value("staff-missing")

    # SQLite history stores unique (run_id, owner) rows under v15 without breaking old v13/v14 reads.
    definition = build_metric_definition(config, cases, source="fixture")
    assert definition.metric_definition_version == 15
    assert definition.values["metrics"]["submitter_grouping"] == "individual_submitters_and_stable_distinct_missing"
    db = tmp_path / "history.sqlite"
    store_snapshot(db, analytics, definition, source="fixture")
    _, owners, _ = load_history(db, source="fixture", definition_hash=definition.definition_hash)
    assert owners.set_index("owner")["in_the_works_count"].to_dict() == {
        "Missing Name Data (named)": 1,
        "Missing Name Data (named 2)": 1,
        "Missing Name Data Jr.": 1,
        "Missing Name Data": 1,
    }

    # Excel Submitted By Activity preserves all 4 groups separately; raw CSV/Normalized keeps original values.
    workbook_path = export_workbook(
        df=cases,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=owners,
        output_path=tmp_path / "audit.xlsx",
    )
    wb = load_workbook(workbook_path, data_only=True)
    ws = wb[WORKBOOK.sheet_names["submitted_by_activity"]]
    excel_owners = {row[0]: row[1] for row in list(ws.iter_rows(values_only=True))[1:] if row[0]}
    assert excel_owners == expected_totals

    # HTML reconciles counts, dropdowns, drilldowns, and keeps Risk free of submitter details.
    markup = render_dashboard(
        df=cases,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=owners,
        output_path=tmp_path / "collision.html",
    ).read_text(encoding="utf-8")
    assert "3 named submitters · 5 cases" in markup
    assert "5 submissions · 3 active named submitters" in markup
    owner_select = re.search(r'<select id="observation-owner">(.*?)</select>', markup, re.DOTALL)
    assert owner_select is not None
    options = re.findall(r'<option value="([^"]*)">', owner_select.group(1))
    # Exceptions contain the 3 flagged open rows (near-match is not flagged); Missing Name Data stays last.
    # Named options sort alphabetically (' (named 2)' precedes ' (named)' in ASCII because ' ' < ')').
    assert options == [
        "",
        "Missing Name Data (named 2)",
        "Missing Name Data (named)",
        "Missing Name Data",
    ]
    staff_select = re.search(r'<select[^>]*id="staff-volume-inspect"[^>]*>(.*?)</select>', markup, re.DOTALL)
    assert staff_select is not None
    staff_options = re.findall(r'<option value="([^"]*)">', staff_select.group(1))
    assert staff_options == [
        "",
        "Missing Name Data (named)",
        "Missing Name Data (named 2)",
        "Missing Name Data Jr.",
        "Missing Name Data",
    ]
    staff_payload = json.loads(
        markup.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    )
    by_id = {row["record_id"]: row for row in staff_payload}
    assert by_id["open-lit-pad"]["owner"] == "Missing Name Data (named)"
    assert by_id["open-lit-pad"]["is_backlog"] is True
    assert by_id["open-disamb-literal"]["owner"] == "Missing Name Data (named 2)"
    assert by_id["open-near-match"]["owner"] == "Missing Name Data Jr."
    assert by_id["open-near-match"]["is_backlog"] is False
    assert by_id["open-blank"]["owner"] == "Missing Name Data"
    risk_payload = json.loads(
        markup.split('id="age-idle-action-data">')[1].split("</script>")[0]
    )
    assert all("owner" not in row for row in risk_payload)

    # Missing-only group still shows 0 named submitters and all cases under Missing Name Data.
    missing_only = minimal.iloc[[1]].copy()
    mo_analytics = build_analytics(missing_only, config=config, generated_at=GENERATED_AT)
    mo_markup = render_dashboard(
        df=missing_only,
        analytics=mo_analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / "missing-only.html",
    ).read_text(encoding="utf-8")
    assert "0 named submitters · 1 case" in mo_markup


def test_collision_family_identities_stay_stable_across_multiple_snapshots_and_excel_reload(
    tmp_path,
):
    from openpyxl import load_workbook
    from workflow_dashboard.dashboard_content import WORKBOOK
    from workflow_dashboard.generation import generate_dashboard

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

    # 4 snapshots where literal "(named)" and "(named 2)" appear, disappear, and reappear
    # with whitespace and case variants.
    runs = [
        (
            pd.Timestamp("2026-10-10T15:00:00Z"),
            [
                _rec("r1-blank", ""),
                _rec("r1-lit", "Missing Name Data"),
            ],
            {
                "Missing Name Data": 1,
                "Missing Name Data (named)": 1,
            },
        ),
        (
            pd.Timestamp("2026-10-11T15:00:00Z"),
            [
                _rec("r2-blank", "   "),
                _rec("r2-lit-1", "  MISSING   name  DATA "),
                _rec("r2-lit-2", "Missing Name Data"),
                _rec("r2-named", "Missing Name Data (named)"),
                _rec("r2-named2", "Missing Name Data (named 2)"),
            ],
            {
                "Missing Name Data": 1,
                "Missing Name Data (named)": 2,
                "Missing Name Data (named 2)": 1,
                "Missing Name Data (named 3)": 1,
            },
        ),
        (
            pd.Timestamp("2026-10-12T15:00:00Z"),
            [
                _rec("r3-blank", None),
                _rec("r3-lit", "missing name data"),
            ],
            {
                "Missing Name Data": 1,
                "Missing Name Data (named)": 1,
            },
        ),
        (
            pd.Timestamp("2026-10-13T15:00:00Z"),
            [
                _rec("r4-blank", ""),
                _rec("r4-lit", "MISSING NAME DATA"),
                _rec("r4-named-upper", "  MISSING   NAME DATA  (NAMED) "),
                _rec("r4-named-1-untouched", "Missing Name Data (named 1)"),
            ],
            {
                "Missing Name Data": 1,
                "Missing Name Data (named)": 1,
                "Missing Name Data (named 2)": 1,
                "Missing Name Data (named 1)": 1,
            },
        ),
    ]

    db_path = tmp_path / "history.sqlite"
    config = DashboardConfig(output_dir=tmp_path / "out", history_db_path=db_path)
    last_result = None
    for ts, recs, _ in runs:
        meta = {"pagination_validated": True, "pages_fetched": 1, "records_fetched": len(recs)}
        last_result = generate_dashboard(config, recs, meta, source="fixture", generated_at=ts)

    assert last_result is not None
    # Verify raw CSV preserves unshifted source submitter text.
    raw_csv = pd.read_csv(last_result["outputs"]["csv"], keep_default_na=False)
    assert set(raw_csv["owner"]) == {
        "",
        "MISSING NAME DATA",
        "MISSING   NAME DATA  (NAMED)",
        "Missing Name Data (named 1)",
    }

    # Verify Excel Owner History after reloading all prior runs from SQLite.
    wb = load_workbook(last_result["outputs"]["excel"], data_only=True)
    ws = wb[WORKBOOK.sheet_names["owner_history"]]
    headers = [cell for cell in next(ws.iter_rows(values_only=True))]
    date_idx = headers.index("snapshot_date")
    owner_idx = headers.index("owner")
    count_idx = headers.index("in_the_works_count")
    by_date: dict[str, dict[str, int]] = {}
    for row in list(ws.iter_rows(values_only=True))[1:]:
        if row[date_idx] is None:
            continue
        day = str(row[date_idx])[:10]
        by_date.setdefault(day, {})[str(row[owner_idx])] = int(row[count_idx])

    assert by_date == {
        "2026-10-10": runs[0][2],
        "2026-10-11": runs[1][2],
        "2026-10-12": runs[2][2],
        "2026-10-13": runs[3][2],
    }


def test_numeric_suffix_grammar_is_strictly_ascii_and_handles_carries_and_long_digits(
    tmp_path,
):
    import json
    from pathlib import Path
    from openpyxl import load_workbook
    from workflow_dashboard.analytics import canonical_submitter, stable_collision_submitter_label
    from workflow_dashboard.dashboard_content import WORKBOOK
    from workflow_dashboard.generation import generate_dashboard
    from workflow_dashboard.history import build_metric_definition, load_history
    from workflow_dashboard.normalization import normalize_records

    long_digits = "9" * 4301
    long_incremented = "1" + "0" * 4301

    assert stable_collision_submitter_label("missing name data (named 9)") == "Missing Name Data (named 10)"
    assert stable_collision_submitter_label("missing name data (named 19)") == "Missing Name Data (named 20)"
    assert stable_collision_submitter_label("missing name data (named 99)") == "Missing Name Data (named 100)"
    assert stable_collision_submitter_label(f"missing name data (named {long_digits})") == (
        f"Missing Name Data (named {long_incremented})"
    )
    # Non-ASCII digits and non-canonical leading zeros must NOT match the ASCII shift grammar.
    assert stable_collision_submitter_label("missing name data (named 2\u0660)") is None
    assert stable_collision_submitter_label("missing name data (named 2\uff10)") is None
    assert stable_collision_submitter_label("missing name data (named 02)") is None
    assert stable_collision_submitter_label("missing name data (named 0)") is None
    assert stable_collision_submitter_label("missing name data (named 1)") is None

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
        _rec("case-blank", ""),
        _rec("case-ascii-20", "Missing Name Data (named 20)"),
        _rec("case-arabic-20", "Missing Name Data (named 2\u0660)"),
        _rec("case-fullwidth-20", "Missing Name Data (named 2\uff10)"),
        _rec("case-carry-9", "Missing Name Data (named 9)"),
        _rec("case-carry-99", "Missing Name Data (named 99)"),
        _rec("case-leading-zero", "Missing Name Data (named 02)"),
        _rec("case-long-digits", f"Missing Name Data (named {long_digits})"),
    ]
    expected_by_id = {
        "case-blank": "Missing Name Data",
        "case-ascii-20": "Missing Name Data (named 21)",
        "case-arabic-20": "Missing Name Data (named 2\u0660)",
        "case-fullwidth-20": "Missing Name Data (named 2\uff10)",
        "case-carry-9": "Missing Name Data (named 10)",
        "case-carry-99": "Missing Name Data (named 100)",
        "case-leading-zero": "Missing Name Data (named 02)",
        "case-long-digits": f"Missing Name Data (named {long_incremented})",
    }

    db_path = tmp_path / "history.sqlite"
    config = DashboardConfig(output_dir=tmp_path / "out", history_db_path=db_path)
    result = generate_dashboard(
        config,
        records,
        {"pagination_validated": True, "pages_fetched": 1, "records_fetched": len(records)},
        source="fixture",
        generated_at=pd.Timestamp("2026-10-14T15:00:00Z"),
    )

    # Raw CSV retains every exact source string untouched.
    raw_csv = pd.read_csv(result["outputs"]["csv"], keep_default_na=False)
    assert dict(zip(raw_csv["record_id"], raw_csv["owner"])) == {
        r["packageID"]: r["submittedBy"] for r in records
    }

    # HTML drilldown payload reconciles case ID membership and named submitter headcount (7 named, 1 blank).
    html_text = Path(result["outputs"]["html"]).read_text(encoding="utf-8")
    assert "7 named submitters · 8 cases" in html_text
    payload = json.loads(
        html_text.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    )
    assert {row["record_id"]: row["owner"] for row in payload} == expected_by_id

    # SQLite history reload and Excel Owner History preserve all 8 groups separately with count 1 each.
    df = normalize_records(records, config)
    definition = build_metric_definition(config, df, source="fixture")
    _, owners, _ = load_history(db_path, source="fixture", definition_hash=definition.definition_hash)
    assert owners.set_index("owner")["in_the_works_count"].to_dict() == {
        label: 1 for label in expected_by_id.values()
    }
    wb = load_workbook(result["outputs"]["excel"], data_only=True)
    ws = wb[WORKBOOK.sheet_names["owner_history"]]
    headers = list(next(ws.iter_rows(values_only=True)))
    owner_idx = headers.index("owner")
    count_idx = headers.index("in_the_works_count")
    excel_owners = {
        str(row[owner_idx]): int(row[count_idx])
        for row in list(ws.iter_rows(values_only=True))[1:]
        if row[owner_idx] is not None
    }
    assert excel_owners == {label: 1 for label in expected_by_id.values()}
    assert canonical_submitter(f"Missing Name Data (named {long_digits})") == (
        f"Missing Name Data (named {long_incremented})"
    )
