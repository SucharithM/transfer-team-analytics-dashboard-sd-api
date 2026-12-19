import json

import pandas as pd
import pytest

from workflow_dashboard.analytics import (
    _evaluation_type_summary,
    build_analytics,
    parse_evaluation_type,
)
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.dashboard_html import render_dashboard
from workflow_dashboard.dashboard_sections import (
    evaluation_type_card as _evaluation_type_card,
    evaluation_type_count_pill as _evaluation_type_count_pill,
    evaluation_type_summary_html as _evaluation_type_summary_html,
)
from .test_dashboard_pdf import _open, _select_tab, browser, page  # noqa: F401
from .test_dashboard_interactions import _settled


def _packages() -> pd.DataFrame:
    rows = [
        {
            "record_id": "nr-open-old",
            "item_label": "No-Rule Transcript Evaluation | Person One | College A",
            "is_terminal": False,
            "submitted_at": "2026-07-01T00:00:00Z",
            "last_activity_at": "2026-07-02T00:00:00Z",
            "age_days": 29.0,
        },
        {
            "record_id": "nr-open-new",
            "item_label": "No-Rule Transcript Evaluation | Person Two | College B",
            "is_terminal": False,
            "submitted_at": "2026-07-29T00:00:00Z",
            "last_activity_at": "2026-07-29T12:00:00Z",
            "age_days": 1.0,
        },
        {
            "record_id": "nr-end-2d",
            "item_label": "No-Rule Transcript Evaluation | Person Three | College C",
            "is_terminal": True,
            "submitted_at": "2026-07-01T00:00:00Z",
            "last_activity_at": "2026-07-03T00:00:00Z",
            "age_days": 2.0,
        },
        {
            "record_id": "nr-end-4d",
            "item_label": "No-Rule Transcript Evaluation | Person Four | College D",
            "is_terminal": True,
            "submitted_at": "2026-07-01T00:00:00Z",
            "last_activity_at": "2026-07-05T00:00:00Z",
            "age_days": 4.0,
        },
        {
            "record_id": "intl-valid",
            "item_label": " International Transcript Evaluation | Person Five | College E ",
            "is_terminal": True,
            "submitted_at": "2026-07-01T00:00:00Z",
            "last_activity_at": "2026-07-06T00:00:00Z",
            "age_days": 5.0,
        },
        {
            "record_id": "intl-invalid",
            "item_label": "International Transcript Evaluation | Person Six | College F",
            "is_terminal": True,
            "submitted_at": "2026-07-02T00:00:00Z",
            "last_activity_at": "2026-07-01T00:00:00Z",
            "age_days": -1.0,
        },
        {
            "record_id": "military-open",
            "item_label": "Military Transcript Evaluation | Person Seven | College G",
            "is_terminal": False,
            "submitted_at": "2026-07-29T00:00:00Z",
            "last_activity_at": "2026-07-29T12:00:00Z",
            "age_days": 1.0,
        },
        {
            "record_id": "malformed",
            "item_label": "A label without delimiters or private fields",
            "is_terminal": False,
            "submitted_at": "2026-07-29T00:00:00Z",
            "last_activity_at": "2026-07-29T12:00:00Z",
            "age_days": -1.0,
        },
    ]
    return pd.DataFrame(rows)


def _summary(
    packages: pd.DataFrame,
    *,
    minimum_wait_completeness: float = 0.95,
    minimum_completion_completeness: float = 0.95,
) -> pd.DataFrame:
    open_packages = packages[~packages["is_terminal"]]
    completed = packages[packages["is_terminal"]]
    backlog = open_packages[open_packages["record_id"].eq("nr-open-old")]
    return _evaluation_type_summary(
        packages,
        generated_at=pd.Timestamp("2026-07-30T16:00:00Z"),
        in_the_works=open_packages,
        backlog=backlog,
        fully_processed=completed,
        minimum_wait_completeness=minimum_wait_completeness,
        minimum_completion_completeness=minimum_completion_completeness,
    )


def test_evaluation_type_parser_uses_only_the_first_of_three_clean_parts() -> None:
    assert (
        parse_evaluation_type(
            " Continuing Student Transcript Evaluation | Private Person | Private College "
        )
        == "Continuing Student"
    )
    assert parse_evaluation_type("No-Rule | Private Person | Private College") == "No-Rule"
    assert parse_evaluation_type("Missing separators") == "Unclassified"
    assert parse_evaluation_type("Type | | College") == "Unclassified"
    assert parse_evaluation_type(None) == "Unclassified"


def test_evaluation_type_summary_calculates_inventory_backlog_and_medians() -> None:
    result = _summary(_packages()).set_index("evaluation_type")

    assert list(result.index) == [
        "No-Rule",
        "International",
        "Military",
        "Unclassified",
    ]
    no_rule = result.loc["No-Rule"]
    assert no_rule["total_count"] == 4
    assert no_rule["in_progress_count"] == 2
    assert no_rule["completed_count"] == 2
    assert no_rule["completion_rate"] == pytest.approx(0.5)
    assert no_rule["backlog_count"] == 1
    assert "backlog_rate" not in result.columns
    assert no_rule["open_age_valid_count"] == 2
    assert no_rule["median_open_age_days"] == pytest.approx(15.0)
    assert no_rule["completion_valid_count"] == 2
    assert no_rule["median_completion_days"] == pytest.approx(3.0)

    international = result.loc["International"]
    assert international["in_progress_count"] == 0
    assert international["completed_count"] == 2
    assert international["completion_rate"] == pytest.approx(1.0)
    assert pd.isna(international["median_open_age_days"])
    assert international["completion_valid_count"] == 1
    assert pd.isna(international["median_completion_days"])

    assert result.loc["Military", "median_open_age_days"] == pytest.approx(1.0)
    assert pd.isna(result.loc["Military", "median_completion_days"])
    assert result.loc["Unclassified", "open_age_valid_count"] == 0
    assert pd.isna(result.loc["Unclassified", "median_open_age_days"])


def test_empty_evaluation_type_summary_omits_backlog_rate() -> None:
    empty = pd.DataFrame()
    result = _evaluation_type_summary(
        empty,
        generated_at=pd.Timestamp("2026-07-30T16:00:00Z"),
        in_the_works=empty,
        backlog=empty,
        fully_processed=empty,
        minimum_wait_completeness=0.95,
        minimum_completion_completeness=0.95,
    )

    assert "backlog_count" in result.columns
    assert "backlog_rate" not in result.columns


def test_evaluation_type_summary_thresholds_are_independent() -> None:
    result = _summary(
        _packages(),
        minimum_wait_completeness=1.0,
        minimum_completion_completeness=0.5,
    ).set_index("evaluation_type")

    assert result.loc["International", "median_completion_days"] == pytest.approx(5.0)
    assert result.loc["No-Rule", "median_open_age_days"] == pytest.approx(15.0)
    assert pd.isna(result.loc["Unclassified", "median_open_age_days"])


def test_low_volume_type_keeps_completion_sample_visible() -> None:
    durations = [78.4, 78.5, 78.6, 78.8, 78.9, 79.0]
    continuing = pd.DataFrame(
        [
            {
                "record_id": f"continuing-{index}",
                "item_label": (
                    "Continuing Student Transcript Evaluation "
                    f"| Private Person {index} | Private College"
                ),
                "is_terminal": True,
                "submitted_at": "2026-01-01T00:00:00Z",
                "last_activity_at": (
                    pd.Timestamp("2026-01-01T00:00:00Z")
                    + pd.Timedelta(days=duration)
                ),
                "age_days": duration,
            }
            for index, duration in enumerate(durations)
        ]
    )
    result = _evaluation_type_summary(
        continuing,
        generated_at=pd.Timestamp("2026-07-30T16:00:00Z"),
        in_the_works=continuing.iloc[0:0],
        backlog=continuing.iloc[0:0],
        fully_processed=continuing,
        minimum_wait_completeness=0.95,
        minimum_completion_completeness=0.95,
    ).iloc[0]

    assert result["evaluation_type"] == "Continuing Student"
    assert result["total_count"] == 6
    assert result["in_progress_count"] == 0
    assert result["completed_count"] == 6
    assert result["completion_valid_count"] == 6
    assert result["median_completion_days"] == pytest.approx(78.7)


def test_evaluation_type_summary_html_is_simplified_and_excludes_pii() -> None:
    summary = _summary(_packages())
    assert summary.attrs["overall_total_count"] == 8
    assert summary.attrs["overall_open_count"] == 4
    assert summary.attrs["overall_completed_count"] == 4
    assert summary.attrs["overall_backlog_count"] == 1
    assert summary.attrs["overall_open_age_valid_count"] == 3
    assert summary.attrs["overall_median_open_age_days"] is None
    assert summary.attrs["overall_completion_valid_count"] == 3
    assert summary.attrs["overall_median_completion_days"] is None

    html_text = _evaluation_type_summary_html(summary)

    assert 'class="eval-type-trigger" data-eval-type="No-Rule"' in html_text
    assert 'class="eval-type-static">International</span>' in html_text
    assert 'aria-sort="descending"' in html_text
    assert 'class="table-sort-button" data-sort-key="backlog"' in html_text
    assert html_text.count("50.0%") == 2  # No-Rule and All types footer
    assert "secondary-value" not in html_text
    assert "metric-sample" not in html_text
    assert "15.0 days" in html_text
    # 100%-valid rows omit the coverage sub-line.
    assert "2/2 valid" not in html_text
    assert "Insufficient Data" in html_text
    # Incomplete coverage still shows valid/total.
    assert "1/2 valid" in html_text
    # Zero-case timing cells show an em-dash rather than Insufficient Data.
    assert 'aria-label="No cases">—</span>' in html_text
    # Backlog risk styling distinguishes non-zero and zero rows.
    assert 'class="numeric-cell backlog-cell is-backlog">1</td>' in html_text
    assert 'class="numeric-cell backlog-cell is-zero">0</td>' in html_text
    # Multi-type tables include the All types footer row and inline completion bars.
    assert '<tfoot><tr><th scope="row" class="evaluation-type-name">All types</th>' in html_text
    assert 'class="eval-pct-bar"' in html_text
    assert "style=" not in html_text
    assert "3/4 valid" in html_text
    assert "Person" not in html_text
    assert "College" not in html_text


def test_single_type_summary_omits_footer_and_formats_partial_coverage() -> None:
    single = pd.DataFrame(
        [
            {
                "evaluation_type": "No-Rule",
                "total_count": 2000,
                "in_progress_count": 1000,
                "completed_count": 1000,
                "completion_rate": 0.5,
                "backlog_count": 0,
                "open_age_valid_count": 990,
                "median_open_age_days": 12.4,
                "completion_valid_count": 1000,
                "median_completion_days": 8.2,
            }
        ]
    )
    html_text = _evaluation_type_summary_html(single)

    assert "<tfoot>" not in html_text
    assert "12.4 days" in html_text
    assert "990/1,000 valid" in html_text
    assert "8.2 days" in html_text
    assert "1,000/1,000 valid" not in html_text
    assert _evaluation_type_count_pill(single) == "1 type · 2,000 cases"


def test_evaluation_type_card_embeds_open_case_drilldown_and_handles_empty(
    tmp_path,
) -> None:
    from workflow_dashboard.dashboard_html import render_dashboard

    df = _packages()
    df["step_name"] = "Transcript Evaluator"
    df["status"] = "InProgress"
    df["owner"] = "Staff Member A"
    df["idle_days"] = 2.0
    analytics = build_analytics(
        df,
        config=DashboardConfig(backlog_age_days=7.0),
        generated_at=pd.Timestamp("2026-07-30T16:00:00Z"),
    )
    card_html = _evaluation_type_card(analytics)

    assert 'id="evaluation-type-summary-table"' in card_html
    assert 'class="eval-table-meta"' in card_html
    assert 'class="eval-table-hint"' in card_html
    assert 'class="eval-scope-note"' in card_html
    assert 'id="evaluation-type-drilldown"' in card_html
    assert 'data-eval-filter="all"' in card_html
    assert 'data-eval-filter="backlog"' in card_html
    assert 'id="evaluation-type-drilldown-data"' not in card_html

    report_html = render_dashboard(
        df=df,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / "eval-shared.html",
    ).read_text(encoding="utf-8")
    assert report_html.count('id="open-case-drilldown-data"') == 1
    assert 'id="evaluation-type-drilldown-data"' not in report_html
    assert 'id="staff-volume-drilldown-data"' not in report_html
    assert report_html.index('id="open-case-drilldown-data"') < report_html.index('id="evaluation-types-panel"')
    assert report_html.index('id="open-case-drilldown-data"') < report_html.index('id="staff-panel"')
    risk_slice = report_html.split('id="risk-panel"', 1)[1].split('id="evaluation-types-panel"', 1)[0]
    assert 'id="open-case-drilldown-data"' not in risk_slice
    payload = json.loads(
        report_html.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    )
    assert len(payload) == 4  # 4 open cases in _packages(), zero completed records
    by_id = {item["record_id"]: item for item in payload}
    assert by_id["nr-open-old"]["evaluation_type"] == "No-Rule"
    assert by_id["nr-open-old"]["is_backlog"] is True
    assert by_id["nr-open-old"]["item_label"] == "No-Rule Transcript Evaluation | Person One | College A"
    assert by_id["nr-open-new"]["is_backlog"] is False
    assert by_id["military-open"]["evaluation_type"] == "Military"
    assert by_id["malformed"]["evaluation_type"] == "Unclassified"

    empty_analytics = build_analytics(
        df.iloc[0:0],
        config=DashboardConfig(),
        generated_at=pd.Timestamp("2026-07-30T16:00:00Z"),
    )
    empty_card = _evaluation_type_card(empty_analytics)
    assert "No evaluation-type cases were identified for this run." in empty_card
    assert 'class="eval-scope-note"' in empty_card
    assert "Included statuses: Needs Review, In Progress, Completed" in empty_card
    assert 'id="evaluation-type-drilldown"' not in empty_card
    assert _evaluation_type_count_pill(pd.DataFrame()) == "0 cases"

    empty_report = render_dashboard(
        df=df.iloc[0:0],
        analytics=empty_analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / "empty-shared.html",
    ).read_text(encoding="utf-8")
    assert empty_report.count('id="open-case-drilldown-data"') == 1
    assert json.loads(
        empty_report.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    ) == []


@pytest.mark.parametrize("width", [1440, 1024, 720, 390])
def test_evaluation_type_meta_row_never_overlaps_across_viewports_and_print(
    page, tmp_path, width
) -> None:
    df = _packages()
    df["step_name"] = "Transcript Evaluator"
    df["status"] = "InProgress"
    df["owner"] = "Staff Member A"
    df["idle_days"] = 2.0
    df["submitted_at"] = pd.to_datetime(df["submitted_at"], utc=True)
    df["last_activity_at"] = pd.to_datetime(df["last_activity_at"], utc=True)
    analytics = build_analytics(
        df,
        config=DashboardConfig(),
        generated_at=pd.Timestamp("2026-07-30T16:00:00Z"),
    )
    report_path = tmp_path / f"eval_meta_{width}.html"
    render_dashboard(
        df=df,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=report_path,
    )
    page.set_viewport_size({"width": width, "height": 900})
    _open(page, report_path)
    _select_tab(page, "evaluation-types-panel")
    _settled(page)

    geometry = page.locator("#evaluation-type-summary-table").evaluate(
        """card => {
          const header = card.querySelector('.table-card-header').getBoundingClientRect();
          const hint = card.querySelector('.eval-table-hint').getBoundingClientRect();
          const scope = card.querySelector('.eval-scope-note').getBoundingClientRect();
          const table = card.querySelector('.table-scroll').getBoundingClientRect();
          const overlaps = (a, b) =>
            a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
          return {
            hintOverlapsScope: overlaps(hint, scope),
            headerOverlapsHint: overlaps(header, hint),
            headerOverlapsScope: overlaps(header, scope),
            hintOverlapsTable: overlaps(hint, table),
            scopeOverlapsTable: overlaps(scope, table),
          };
        }"""
    )
    assert not any(geometry.values()), geometry

    if width == 1440:
        page.emulate_media(media="print")
        print_state = page.locator("#evaluation-type-summary-table").evaluate(
            """card => {
              const hintStyle = getComputedStyle(card.querySelector('.eval-table-hint'));
              const scopeStyle = getComputedStyle(card.querySelector('.eval-scope-note'));
              const scopeRect = card.querySelector('.eval-scope-note').getBoundingClientRect();
              const tableRect = card.querySelector('.table-scroll').getBoundingClientRect();
              return {
                hintHidden: hintStyle.display === 'none',
                scopeVisible: scopeStyle.display !== 'none' && scopeRect.height > 0,
                scopeAboveTable: scopeRect.bottom <= tableRect.top + 1,
              };
            }"""
        )
        assert print_state["hintHidden"]
        assert print_state["scopeVisible"]
        assert print_state["scopeAboveTable"]


def test_prepare_evaluation_summary_and_observations_preserve_inputs_and_coverage(
    tmp_path,
) -> None:
    from workflow_dashboard.dashboard_views import (
        prepare_evaluation_summary,
        prepare_observations,
    )

    packages = _packages()
    packages.index = pd.Index([5, 11, 22, 33, 44, 55, 66, 77])
    packages.attrs["marker"] = "keep"
    original_packages = packages.copy(deep=True)
    config = DashboardConfig(old_age_days=20, stale_idle_days=4)
    analytics = build_analytics(
        packages, config=config, generated_at=pd.Timestamp("2026-07-30T16:00:00Z")
    )
    summary = analytics.chart_tables["evaluation_type_summary"]
    original_summary = summary.copy(deep=True)
    original_summary_attrs = dict(summary.attrs)
    original_exceptions = analytics.exceptions.copy(deep=True)
    original_exceptions_attrs = dict(analytics.exceptions.attrs)

    eval_view = prepare_evaluation_summary(summary)
    assert eval_view.type_count == 4
    assert eval_view.total_cases == 8
    assert eval_view.totals is not None
    assert eval_view.totals.total_count == 8
    assert eval_view.totals.open_count == 4
    assert eval_view.totals.completed_count == 4
    assert eval_view.totals.open_age_valid_count == 3
    assert eval_view.totals.median_open_age_days is None
    assert eval_view.totals.completion_valid_count == 3
    assert eval_view.totals.median_completion_days is None

    # Single-type sliced summary uses sliced row counts (not stale attrs) and omits footer totals.
    sliced_single = summary.iloc[:1].copy()
    single_view = prepare_evaluation_summary(sliced_single)
    assert single_view.type_count == 1
    assert single_view.total_cases == int(sliced_single["total_count"].iloc[0])
    assert _evaluation_type_count_pill(sliced_single) == f"1 type · {single_view.total_cases:,} cases"
    assert single_view.totals is None
    empty_view = prepare_evaluation_summary(summary.iloc[:0].copy())
    assert empty_view.type_count == 0
    assert empty_view.rows == ()
    assert empty_view.totals is None

    obs_view = prepare_observations(analytics, df=packages)
    assert obs_view.presentation.old_age_days == 20
    assert obs_view.presentation.stale_idle_days == 4
    render_dashboard(
        df=packages,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / "task08.html",
    )

    pd.testing.assert_frame_equal(packages, original_packages)
    assert packages.attrs == {"marker": "keep"}
    pd.testing.assert_frame_equal(summary, original_summary)
    assert summary.attrs == original_summary_attrs
    pd.testing.assert_frame_equal(analytics.exceptions, original_exceptions)
    assert analytics.exceptions.attrs == original_exceptions_attrs


def test_prepare_open_case_rows_reconciles_nonconsecutive_indexes_nulls_and_risk_separation(
    tmp_path,
) -> None:
    from workflow_dashboard.dashboard_content import MISSING_SUBMITTER
    from workflow_dashboard.dashboard_html import render_dashboard
    from workflow_dashboard.dashboard_views import (
        OPEN_CASE_FIELDS,
        prepare_open_case_rows,
        prepare_staff_volume,
    )

    generated_at = pd.Timestamp("2026-07-30T16:00:00Z")
    df = pd.DataFrame(
        [
            {
                "record_id": "done-first",
                "item_label": "No-Rule | Person A | College A",
                "step_name": "End",
                "status": "Completed",
                "owner": "Alex Smith",
                "is_terminal": True,
                "submitted_at": "2026-07-01T12:00:00Z",
                "last_activity_at": "2026-07-10T12:00:00Z",
                "age_days": 9.0,
                "idle_days": 0.0,
                "internal_notes": "never-export-me",
            },
            {
                "record_id": "open-backlog",
                "item_label": "No-Rule | Person B | College B",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "owner": "alex smith",
                "is_terminal": False,
                "submitted_at": "2026-07-10T16:00:00Z",
                "last_activity_at": "2026-07-28T16:00:00Z",
                "age_days": 20.0,
                "idle_days": 2.0,
                "internal_notes": "never-export-me",
            },
            {
                "record_id": "open-fresh",
                "item_label": "Military Transcript Evaluation | Person C | College C",
                "step_name": "Registrar Review",
                "status": "InProgress",
                "owner": "Staff Member B",
                "is_terminal": False,
                "submitted_at": "2026-07-27T16:00:00Z",
                "last_activity_at": "2026-07-29T16:00:00Z",
                "age_days": 3.0,
                "idle_days": 1.0,
                "internal_notes": "never-export-me",
            },
            {
                "record_id": "  ",
                "item_label": None,
                "step_name": None,
                "status": "InProgress",
                "owner": None,
                "is_terminal": False,
                "submitted_at": pd.NaT,
                "last_activity_at": pd.NaT,
                "age_days": float("nan"),
                "idle_days": float("nan"),
                "internal_notes": "never-export-me",
            },
        ],
        index=pd.Index([101, 205, 309, 412]),
    )
    df.attrs["source_marker"] = "untouched"
    original_df = df.copy(deep=True)
    analytics = build_analytics(
        df,
        config=DashboardConfig(backlog_age_days=7.0),
        generated_at=generated_at,
    )
    original_open = analytics.in_the_works.copy(deep=True)
    original_backlog = analytics.backlog.copy(deep=True)
    staff_volume = prepare_staff_volume(analytics, df)

    rows = prepare_open_case_rows(analytics, staff_volume=staff_volume, df=df)
    assert len(rows) == 3
    assert [row.record_id for row in rows] == ["open-backlog", "open-fresh", "Missing"]
    assert all(tuple(row.to_dict().keys()) == OPEN_CASE_FIELDS for row in rows)

    by_id = {row.record_id: row for row in rows}
    assert by_id["open-backlog"].is_backlog is True
    assert by_id["open-backlog"].evaluation_type == "No-Rule"
    assert by_id["open-backlog"].owner == "Alex Smith"
    assert by_id["open-backlog"].age_days == pytest.approx(20.0)
    assert by_id["open-backlog"].idle_days == pytest.approx(2.0)
    assert by_id["open-backlog"].age_label == "20.0 days"
    assert by_id["open-backlog"].idle_label == "2.0 days"

    assert by_id["open-fresh"].is_backlog is False
    assert by_id["open-fresh"].evaluation_type == "Military"
    assert by_id["open-fresh"].owner == "Staff Member B"

    null_row = by_id["Missing"]
    assert null_row.is_backlog is False
    assert null_row.evaluation_type == "Unclassified"
    assert null_row.item_label == ""
    assert null_row.step_name == "No step"
    assert null_row.owner == MISSING_SUBMITTER
    assert null_row.age_days is None
    assert null_row.idle_days is None
    assert null_row.age_label == "—"
    assert null_row.idle_label == "—"
    assert null_row.last_activity_at == ""

    report_path = tmp_path / "open-case-rows.html"
    render_dashboard(
        df=df,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=report_path,
    )
    markup = report_path.read_text(encoding="utf-8")
    assert markup.count('id="open-case-drilldown-data"') == 1
    assert 'id="evaluation-type-drilldown-data"' not in markup
    assert 'id="staff-volume-drilldown-data"' not in markup
    shared_payload = json.loads(
        markup.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    )
    risk_payload = json.loads(
        markup.split('id="age-idle-action-data">')[1].split("</script>")[0]
    )

    assert shared_payload == [row.to_dict() for row in rows]
    assert "never-export-me" not in markup
    assert len(risk_payload) == 2  # Null-timing open case excluded from Risk
    for risk_row in risk_payload:
        assert "owner" not in risk_row
        assert "evaluation_type" not in risk_row
        assert "is_backlog" not in risk_row

    pd.testing.assert_frame_equal(df, original_df)
    assert df.attrs == {"source_marker": "untouched"}
    pd.testing.assert_frame_equal(analytics.in_the_works, original_open)
    pd.testing.assert_frame_equal(analytics.backlog, original_backlog)


def test_shared_open_case_payload_round_trips_special_characters_safely(tmp_path) -> None:
    from workflow_dashboard.dashboard_html import render_dashboard

    tricky_label = 'No-Rule | O\'Brien & "Lee" </script> <img src=x> — Café | Uni'
    tricky_owner = 'Renée O\'Connor & <Alex> </script>'
    df = pd.DataFrame(
        [
            {
                "record_id": 'pkg-"<&>"-1',
                "item_label": tricky_label,
                "step_name": "Review & <Verify>",
                "status": "InProgress",
                "owner": tricky_owner,
                "is_terminal": False,
                "submitted_at": "2026-07-10T16:00:00Z",
                "last_activity_at": "2026-07-28T16:00:00Z",
                "age_days": 20.0,
                "idle_days": 2.0,
            }
        ]
    )
    analytics = build_analytics(
        df,
        config=DashboardConfig(backlog_age_days=7.0),
        generated_at=pd.Timestamp("2026-07-30T16:00:00Z"),
    )
    markup = render_dashboard(
        df=df,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=tmp_path / "special-chars.html",
    ).read_text(encoding="utf-8")

    raw_json_fragment = markup.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    assert "</script>" not in raw_json_fragment.lower()
    assert "<" not in raw_json_fragment
    assert ">" not in raw_json_fragment
    assert "&" not in raw_json_fragment

    payload = json.loads(raw_json_fragment)
    assert len(payload) == 1
    assert payload[0]["record_id"] == 'pkg-"<&>"-1'
    assert payload[0]["item_label"] == tricky_label
    assert payload[0]["step_name"] == "Review & <Verify>"
    assert payload[0]["owner"] == tricky_owner
