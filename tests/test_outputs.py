from openpyxl import load_workbook
import pandas as pd

from workflow_dashboard.charts.trends import line_chart as _line_chart
from workflow_dashboard.dashboard_html import render_dashboard
from workflow_dashboard.dashboard_observations import (
    observation_table_html as _table_html,
)
from workflow_dashboard.dashboard_views import (
    latest_daily_history as _latest_daily_history,
)
from workflow_dashboard.excel_export import export_workbook

from .test_analytics_cohorts import GENERATED_AT, build_sample_analytics, sample_cases


def _history_frames(analytics):
    history = pd.DataFrame(
        [
            {
                "run_id": "run-1",
                "generated_at": GENERATED_AT,
                "snapshot_date": GENERATED_AT.date(),
                "backlog_count": analytics.snapshot_metrics["backlog_count"],
                "in_the_works_count": analytics.snapshot_metrics["in_the_works_count"],
                "median_age_days": analytics.snapshot_metrics["median_age_days"],
                "reached_end_today_count": analytics.snapshot_metrics[
                    "reached_end_today_count"
                ],
                "exception_count": analytics.snapshot_metrics["exception_count"],
            }
        ]
    )
    owners = analytics.chart_tables["owner_workload"].rename(
        columns={"count": "in_the_works_count"}
    )
    owners["run_id"] = "run-1"
    owners["generated_at"] = GENERATED_AT
    owners["snapshot_date"] = GENERATED_AT.date()
    owners["source"] = "fixture"
    return history, owners


def test_saved_run_trends_use_latest_eastern_snapshot_per_day() -> None:
    history = pd.DataFrame(
        [
            {
                "run_id": "run-a",
                "generated_at": "2026-07-20T14:00:00Z",
                "median_age_days": 1.0,
                "age_valid_count": 1,
                "age_total_count": 4,
            },
            {
                "run_id": "run-b",
                "generated_at": "2026-07-20T18:00:00Z",
                "median_age_days": 2.0,
                "age_valid_count": 2,
                "age_total_count": 4,
            },
            {
                "run_id": "run-c",
                "generated_at": "2026-07-21T03:30:00Z",
                "median_age_days": 3.0,
                "age_valid_count": 3,
                "age_total_count": 4,
            },
            {
                "run_id": "run-e",
                "generated_at": "2026-07-21T16:00:00Z",
                "median_age_days": 5.0,
                "age_valid_count": 5,
                "age_total_count": 6,
            },
            {
                "run_id": "run-f",
                "generated_at": "2026-07-21T16:00:00Z",
                "median_age_days": pd.NA,
                "age_valid_count": 0,
                "age_total_count": 6,
            },
        ]
    )

    latest = _latest_daily_history(history)
    chart = _line_chart(
        history,
        "median_age_days",
        "Median Open-Case Age Trend",
        "Days",
        one_decimal=True,
        coverage_columns=("age_valid_count", "age_total_count"),
    )

    assert latest["run_id"].tolist() == ["run-c", "run-f"]
    assert list(chart.data[0].x) == [pd.Timestamp("2026-07-20"), pd.Timestamp("2026-07-21")]
    assert chart.data[0].y[0] == 3.0
    assert pd.isna(chart.data[0].y[1])
    assert chart.data[0].connectgaps is False
    assert chart.data[0].customdata[1][1] == 'Insufficient Data'
    assert chart.data[0].customdata[0][0] == "2026-07-20 11:30 PM EDT"
    assert chart.data[0].customdata[0][2] == "3/4 valid"
    assert chart.layout.xaxis.title.text == "Date"
    assert chart.layout.xaxis.dtick == 86400000
    assert chart.layout.xaxis.tickformat == "%b %-d"


def test_dashboard_uses_executive_title_and_updated_chart_layout(tmp_path) -> None:
    analytics = build_sample_analytics()
    history, owners = _history_frames(analytics)
    html_path = tmp_path / "dashboard.html"

    render_dashboard(
        df=sample_cases(),
        analytics=analytics,
        history=history,
        owner_history=owners,
        output_path=html_path,
    )
    html_text = html_path.read_text(encoding="utf-8")

    assert analytics.dashboard_title in html_text
    assert "Run Time" not in html_text
    assert "Run time" not in html_text
    assert "cases have been open for more than 7 days since submission" in html_text
    assert "Daily completions through yesterday" in html_text
    assert "once a full week is available" in html_text
    assert "The current month shows progress so far" in html_text
    assert "Where open cases are in the evaluation process" in html_text
    assert "reached End appear as Completed" in html_text
    assert "Current open cases" in html_text
    assert "Cases by status" in html_text
    assert "Open cases by submitter" in html_text
    assert "Progress and aging of open cases" in html_text
    assert "Open cases by age and activity" in html_text
    assert 'id="plot-age-idle-action-matrix"' in html_text
    assert 'id="age-idle-action-drilldown"' in html_text
    assert 'data-action-bucket="backlog_stale"' in html_text
    assert "Up to 7 days · Active" in html_text
    assert "Up to 7 days · Idle" in html_text
    assert 'plot.on("plotly_click"' in html_text
    assert "excluded for missing or invalid timing" in html_text
    assert (
        "Counts open cases by workflow step and submission age. Cell labels and row totals "
        "show volume; colors progress from lower-risk recently opened cases to higher-risk "
        "aged / older cases, with color intensity scaled consistently across the matrix. "
        "Cases with missing or negative ages are excluded from the bands and reported as "
        "Age unavailable in hover details. Backlog means open for more than 7 days since submission."
    ) in html_text
    for label in (
        "Median Case-Open Age",
        "Typical Idle Time",
        "Current open cases",
        "Progress and aging of open cases",
        "Open cases by age and activity",
    ):
        assert f'aria-label="About {label}"' in html_text
    for title in (
        "Current open cases",
        "Progress and aging of open cases",
        "Open cases by age and activity",
    ):
        assert f'aria-label="{title}"' in html_text
        assert f"<h2>{title}</h2>" in html_text
    assert "Cases completed — last 7 days" in html_text
    assert "Open cases by submitter over time" not in html_text
    assert "Daily completed cases" in html_text
    assert "grouped as Other" in html_text
    assert '"hole":0.58' not in html_text
    assert html_text.count('class="card-count-pill"') == 10
    assert 'class="staff-grid"' in html_text
    assert 'id="staff-volume-drilldown"' in html_text
    assert 'id="staff-volume-inspect"' in html_text
    assert 'class="staff-heatmap-scale"' in html_text
    assert "Staff activity" not in html_text
    assert 'class="status-kpi-grid"' in html_text
    assert 'class="status-bar-svg"' in html_text
    assert '<div class="risk-grid">' in html_text
    assert 'id="evaluation-type-summary-table"' in html_text
    assert 'id="evaluation-type-drilldown"' in html_text
    assert 'class="table-sort-button"' in html_text
    assert 'class="eval-pct-bar"' in html_text
    assert 'id="eval-open-backlog-card"' not in html_text
    assert 'id="eval-timing-card"' not in html_text
    assert 'id="eval-type-mix-visual"' not in html_text
    assert "Case Overview" not in html_text
    assert "Evaluation Types" in html_text
    assert "Evaluation progress" in html_text
    assert "Total cases" in html_text
    assert "Package mix" not in html_text
    assert "Total Packages" not in html_text
    assert "Median open age" in html_text
    assert "Median completion time" in html_text
    assert "Each median includes its valid/total sample" not in html_text
    assert "evaluation-type-table" in html_text
    assert "evaluation-type-section" not in html_text
    assert ".evaluation-type-table-container .table-card-header" not in html_text
    assert ".data-table.evaluation-type-table th," in html_text
    assert "min-width: 760px" in html_text
    assert "Service Performance" not in html_text
    assert "evaluation-type-grid" not in html_text
    assert 'id="plot-evaluation-type-volume"' not in html_text
    assert 'id="plot-evaluation-type-backlog"' not in html_text
    assert 'id="plot-evaluation-type-completion"' not in html_text
    assert "P75" not in html_text
    assert "P90" not in html_text
    assert 'class="chart-container chart-container-wide"' in html_text
    assert ".chart-container-wide .js-plotly-plot" in html_text
    assert "min-width: 720px" in html_text
    assert ".chart-container-wide .card-heading" in html_text
    assert "position: sticky" in html_text
    assert "Steps with older cases appear first" in html_text
    assert "valid/total sample used for its median age" not in html_text
    assert "<th>Package ID</th>" in html_text
    assert '<td data-field="record_id">missing-date</td>' in html_text
    assert "<th>Record Id</th>" not in html_text
    assert "grid-template-columns: repeat(4, minmax(0, 1fr))" in html_text
    assert html_text.index("Cases Completed Today") < html_text.index(
        "Total Completed Cases"
    )
    assert html_text.index('aria-labelledby="trends-title"') < html_text.index(
        'aria-labelledby="staff-title"'
    )
    assert html_text.index(
        'aria-labelledby="evaluation-types-title"'
    ) < html_text.index('aria-labelledby="trends-title"')
    assert (
        html_text.index('aria-label="Daily completed cases"')
        < html_text.index('aria-label="Cases completed by month"')
        < html_text.rindex('aria-label="Cases completed — last 7 days"')
        < html_text.index('aria-label="Backlog trend — open cases over 7 days"')
        < html_text.index('aria-label="Median open-case age trend"')
    )
    assert html_text.index('aria-label="Open cases by submitter"') < html_text.index(
        'aria-label="Median open-case age by workflow step"'
    )
    assert html_text.index(
        'aria-label="Median open-case age by workflow step"'
    ) < html_text.index('aria-label="Progress and aging of open cases"')
    assert html_text.index(
        'aria-label="Progress and aging of open cases"'
    ) < html_text.index('aria-label="Open cases by age and activity"')
    assert ">I understand</button>" not in html_text
    assert "notice.showModal()" not in html_text
    assert "Please note that the dashboard metrics" not in html_text
    assert "Designed and Developed by" not in html_text
    assert "Developed by" in html_text
    assert "<strong>Sucharith Madhusoodana</strong>" in html_text


def test_case_observations_retain_package_labels_and_all_rows_in_age_order() -> None:
    exceptions = pd.DataFrame(
        [
            {
                "exception_reasons": "Review",
                "record_id": f"case-{age}",
                "age_days": float(age),
            }
            for age in range(102)
        ]
        + [
            {
                "exception_reasons": "Missing case submission date",
                "record_id": "missing-age",
                "age_days": pd.NA,
            }
        ]
    )

    package_label = (
        "No-Rule Transcript Evaluation | Demo Student 001 | Example Institution"
    )
    exceptions.loc[0, "item_label"] = package_label
    table_html = _table_html(exceptions)

    assert f'<td data-field="item_label">{package_label}</td>' in table_html
    assert table_html.index('>case-101</td>') < table_html.index('>case-100</td>')
    assert '>case-2</td>' in table_html
    assert '>case-1</td>' in table_html
    assert '>case-0</td>' in table_html
    assert '>missing-age</td>' in table_html
    assert table_html.count('<tr data-package-id=') == len(exceptions)
    assert table_html.index('>case-0</td>') < table_html.index(
        '>missing-age</td>'
    )


def test_workbook_contains_in_the_works_and_backlog_sheets(tmp_path) -> None:
    analytics = build_sample_analytics()
    history, owners = _history_frames(analytics)
    workbook_path = tmp_path / "audit.xlsx"

    export_workbook(
        df=sample_cases(),
        analytics=analytics,
        history=history,
        owner_history=owners,
        output_path=workbook_path,
    )
    workbook = load_workbook(workbook_path, read_only=True)

    assert workbook["Summary"]["A1"].value == analytics.dashboard_title
    assert workbook["Summary"]["A7"].value == "Total Completed Cases"
    assert workbook["Summary"]["B7"].value == "1"
    assert "In The Works" in workbook.sheetnames
    assert "Backlog" in workbook.sheetnames
    assert "Owner History" in workbook.sheetnames
    assert "Current Backlog" not in workbook.sheetnames
    assert workbook["Owner History"].max_row > 1
    rows = list(workbook["Age By Step"].values)
    steps = {row[0]: dict(zip(rows[0], row)) for row in rows[1:]}
    assert steps["Review"]["age_valid_count"] == 3
    assert steps["Review"]["age_total_count"] == 4
    assert steps["Review"]["age_days"] is None
    assert steps["Faculty Review"]["age_valid_count"] == 1
    assert steps["Faculty Review"]["age_total_count"] == 1
    assert steps["Faculty Review"]["age_days"] == 8.0
    workbook.close()


def test_workbook_leaves_partial_rolling_windows_blank(tmp_path) -> None:
    analytics = build_sample_analytics()
    history, owners = _history_frames(analytics)
    analytics.chart_tables["daily_closures"] = pd.DataFrame(
        {
            "closed_date": pd.date_range("2026-07-14", periods=7, freq="D"),
            "closed_count": [1] * 7,
            "rolling_7_day_avg": [float("nan")] * 6 + [1.0],
        }
    )
    workbook_path = tmp_path / "rolling-average.xlsx"

    export_workbook(
        df=sample_cases(),
        analytics=analytics,
        history=history,
        owner_history=owners,
        output_path=workbook_path,
    )
    workbook = load_workbook(workbook_path, data_only=True)
    sheet = workbook["Daily Closures"]
    headers = {cell.value: cell.column for cell in next(sheet.iter_rows(max_row=1))}
    average_column = headers["rolling_7_day_avg"]

    assert [
        sheet.cell(row=row, column=average_column).value for row in range(2, 8)
    ] == [None] * 6
    assert sheet.cell(row=8, column=average_column).value == 1.0
    assert sheet.cell(row=8, column=average_column).number_format == "0.0"


def test_workbook_exports_internal_zero_month_without_trailing_report_month(
    tmp_path,
) -> None:
    analytics = build_sample_analytics()
    history, owners = _history_frames(analytics)
    analytics.chart_tables["closed_by_month"] = pd.DataFrame(
        {
            "closed_month": ["2026-01", "2026-02", "2026-03"],
            "closed_month_label": ["Jan 2026", "Feb 2026", "Mar 2026"],
            "closed_count": [1, 0, 1],
            "median_completion_days": [10.0, pd.NA, 12.0],
            "completion_valid_count": [1, 0, 1],
            "completion_total_count": [1, 0, 1],
        }
    )
    workbook_path = tmp_path / "monthly-closures.xlsx"

    export_workbook(
        df=sample_cases(),
        analytics=analytics,
        history=history,
        owner_history=owners,
        output_path=workbook_path,
    )
    workbook = load_workbook(workbook_path, data_only=True)
    sheet = workbook["Closed By Month"]
    rows = list(sheet.iter_rows(values_only=True))
    headers = {value: index for index, value in enumerate(rows[0])}

    assert [row[headers["closed_month"]] for row in rows[1:]] == [
        "2026-01",
        "2026-02",
        "2026-03",
    ]
    assert rows[2][headers["closed_count"]] == 0
    assert rows[2][headers["median_completion_days"]] is None


def test_workbook_exports_monthly_completion_history(tmp_path) -> None:
    analytics = build_sample_analytics()
    history, owners = _history_frames(analytics)
    monthly_history = pd.DataFrame(
        [
            {
                "run_id": "run-1",
                "generated_at": GENERATED_AT,
                "snapshot_date": GENERATED_AT.date(),
                "source": "fixture",
                "definition_hash": "definition",
                "metric_definition_version": 8,
                "app_version": "0.2.0",
                "closed_month": "2026-07",
                "closed_count": 2,
                "median_completion_days": pd.NA,
                "completion_valid_count": 1,
                "completion_total_count": 2,
            }
        ]
    )
    workbook_path = tmp_path / "completion-history.xlsx"

    export_workbook(
        df=sample_cases(),
        analytics=analytics,
        history=history,
        owner_history=owners,
        monthly_completion_history=monthly_history,
        output_path=workbook_path,
    )

    workbook = load_workbook(workbook_path, data_only=True)
    rows = list(workbook["Completion History"].iter_rows(values_only=True))
    headers = {value: index for index, value in enumerate(rows[0])}
    assert rows[1][headers["closed_count"]] == 2
    assert rows[1][headers["median_completion_days"]] is None
    assert rows[1][headers["completion_valid_count"]] == 1
    assert rows[1][headers["completion_total_count"]] == 2


def test_prepare_time_series_shares_eastern_dedup_and_new_year_seven_day_window() -> None:
    from dataclasses import replace
    from workflow_dashboard.dashboard_data import chart_data
    from workflow_dashboard.dashboard_views import prepare_time_series

    as_of = pd.Timestamp("2027-01-03T15:00:00Z")
    daily = pd.DataFrame(
        {
            "closed_date": pd.to_datetime(["2026-12-30", "2027-01-01", "2027-01-03"]),
            "closed_count": [2, 3, 9],  # 2027-01-03 is incomplete (report day) -> excluded
        }
    )
    analytics = replace(
        build_sample_analytics(),
        generated_at=as_of,
        chart_tables={**build_sample_analytics().chart_tables, "daily_closures": daily},
    )
    history = pd.DataFrame(
        [
            {"run_id": "r1", "generated_at": "2027-01-01T03:00:00Z", "backlog_count": 4},  # Dec 31 ET
            {"run_id": "r2", "generated_at": "2027-01-01T04:30:00Z", "backlog_count": 6},  # Dec 31 ET later
            {"run_id": "r3", "generated_at": "2027-01-01T16:00:00Z", "backlog_count": 7},  # Jan 1 ET
        ]
    )
    original_history = history.copy(deep=True)
    series = prepare_time_series(analytics, history)

    assert series.daily_history["run_id"].tolist() == ["r2", "r3"]
    assert series.recent_closures is not None
    assert len(series.recent_closures) == 7
    assert series.recent_closures["closed_date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-12-27",
        "2026-12-28",
        "2026-12-29",
        "2026-12-30",
        "2026-12-31",
        "2027-01-01",
        "2027-01-02",
    ]
    assert series.recent_closures_total == 5
    disclosure = chart_data("recent_closures", "Cases completed — last 7 days", analytics, time_series=series)
    assert "<td>2026-12-30</td><td>2</td>" in disclosure
    assert "<td>2027-01-01</td><td>3</td>" in disclosure
    assert "2027-01-03" not in disclosure
    pd.testing.assert_frame_equal(history, original_history)
