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


def test_workbook_streaming_ooxml_handles_empty_special_chars_dates_and_styles(
    tmp_path,
) -> None:
    import datetime as dt
    import xml.etree.ElementTree as ET
    import zipfile
    from workflow_dashboard import theme
    from workflow_dashboard.analytics import build_analytics
    from workflow_dashboard.config import DashboardConfig

    # 1. Empty workbook: all sheets parse cleanly as XML and load via openpyxl.
    empty_df = sample_cases().iloc[:0].copy()
    empty_analytics = build_analytics(
        empty_df, config=DashboardConfig(), generated_at=GENERATED_AT
    )
    empty_path = tmp_path / "empty.xlsx"
    export_workbook(
        df=empty_df,
        analytics=empty_analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=empty_path,
    )
    with zipfile.ZipFile(empty_path, "r") as archive:
        for member in archive.namelist():
            if member.endswith(".xml") or member.endswith(".rels"):
                ET.fromstring(archive.read(member))
    wb_empty = load_workbook(empty_path)
    try:
        assert len(wb_empty.sheetnames) == 12
        assert wb_empty["Normalized Records"].max_row == 1
        assert "NormalizedRecordsTable" in wb_empty["Normalized Records"].tables
        assert wb_empty["Normalized Records"].tables["NormalizedRecordsTable"].ref.endswith("2")
    finally:
        wb_empty.close()

    # 2. Special chars, whitespace preservation, control chars, >32k strings,
    # pre-1900 & DST dates, formulas, booleans, decimals, and exact style parity.
    cases = sample_cases().copy()
    long_text = "A" * 33000
    padded_text = "  leading & <trailing> \t\n spaces  "
    control_text = "Clean\x00\x0bText"
    cases.loc[cases.index[0], "item_label"] = padded_text
    cases.loc[cases.index[1], "item_label"] = control_text
    cases.loc[cases.index[2], "item_label"] = long_text
    cases.loc[cases.index[3], "item_label"] = "=SUM(A1:A2)"
    # Pre-1900-03-01 timestamp (tests Excel 1900 leap-year bug parity) and DST edge.
    cases.loc[cases.index[0], "submitted_at"] = pd.Timestamp("1900-02-15T12:00:00Z")
    cases.loc[cases.index[1], "submitted_at"] = pd.Timestamp("2026-03-08T07:30:00Z")
    analytics = build_analytics(cases, config=DashboardConfig(), generated_at=GENERATED_AT)
    history, owners = _history_frames(analytics)
    history["snapshot_date"] = [dt.date(2026, 7, 20)]

    rich_path = tmp_path / "rich.xlsx"
    export_workbook(
        df=cases,
        analytics=analytics,
        history=history,
        owner_history=owners,
        output_path=rich_path,
    )
    with zipfile.ZipFile(rich_path, "r") as archive:
        sheet2_xml = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
        assert 'xml:space="preserve"' in sheet2_xml
        for member in archive.namelist():
            if member.endswith(".xml") or member.endswith(".rels"):
                ET.fromstring(archive.read(member))

    wb = load_workbook(rich_path, data_only=False)
    try:
        ws = wb["Normalized Records"]
        headers = {cell.value: cell.column for cell in next(ws.iter_rows(max_row=1))}
        item_col = headers["item_label"]
        sub_col = headers["submitted_at"]
        age_col = headers["age_days"]
        term_col = headers["is_terminal"]

        assert ws.cell(row=2, column=item_col).value == padded_text
        assert ws.cell(row=3, column=item_col).value == "CleanText"
        assert ws.cell(row=4, column=item_col).value == "A" * 32000
        assert ws.cell(row=5, column=item_col).value == "=SUM(A1:A2)"
        assert ws.cell(row=5, column=item_col).data_type == "s"
        assert ws.cell(row=2, column=item_col).alignment.wrap_text is True
        assert not ws.cell(row=2, column=headers["package_id"]).alignment.wrap_text
        assert ws.cell(row=2, column=headers["package_id"]).alignment.vertical == "top"
        assert ws.cell(row=2, column=sub_col).number_format == "yyyy-mm-dd hh:mm"
        # 1900-02-15 12:00 UTC -> 1900-02-15 07:00 EST
        assert ws.cell(row=2, column=sub_col).value == dt.datetime(1900, 2, 15, 7, 0)
        # 2026-03-08 07:30 UTC -> 2026-03-08 03:30 EDT (after spring-forward)
        assert ws.cell(row=3, column=sub_col).value == dt.datetime(2026, 3, 8, 3, 30)
        assert ws.cell(row=2, column=age_col).number_format == "0.0"
        assert isinstance(ws.cell(row=2, column=term_col).value, bool)
        assert ws.freeze_panes == "A2"
        assert ws.sheet_view.showGridLines is False
        assert ws.cell(row=1, column=1).font.bold is True
        assert ws.cell(row=2, column=1).border.bottom.style == "thin"

        # Non-_at datetime (Daily Closures.closed_date) & date (History Trends.snapshot_date)
        daily_ws = wb["Daily Closures"]
        if daily_ws.max_row >= 2:
            assert isinstance(daily_ws.cell(row=2, column=1).value, dt.datetime)
            assert daily_ws.cell(row=2, column=1).number_format == "yyyy-mm-dd h:mm:ss"
        hist_ws = wb["History Trends"]
        hist_headers = {c.value: c.column for c in next(hist_ws.iter_rows(max_row=1))}
        snap_cell = hist_ws.cell(row=2, column=hist_headers["snapshot_date"])
        assert snap_cell.number_format == "yyyy-mm-dd"
        assert isinstance(snap_cell.value, (dt.date, dt.datetime))

        # Every non-empty cell across all 12 sheets carries configured font and zero formulas.
        for sheet in wb:
            for row in sheet.iter_rows():
                for cell in row:
                    assert cell.data_type != "f", (sheet.title, cell.coordinate)
                    if cell.value is not None:
                        assert cell.font.name == theme.value("workbook-font-family"), (
                            sheet.title,
                            cell.coordinate,
                        )

        # Direct cell-by-cell parity against openpyxl's reference _write_dataframe path.
        from openpyxl import Workbook
        from workflow_dashboard.excel_export import _excel_ready, _write_dataframe

        ref_wb = Workbook()
        ref_ws = ref_wb.active
        _write_dataframe(
            ref_ws,
            _excel_ready(cases),
            table_name="NormalizedRecordsTable",
            apply_sheet_layout=True,
        )
        ref_path = tmp_path / "ref.xlsx"
        ref_wb.save(ref_path)
        ref_loaded = load_workbook(ref_path, data_only=False)
        try:
            ref_sheet = ref_loaded.active
            assert ws.max_row == ref_sheet.max_row
            assert ws.max_column == ref_sheet.max_column
            for r in range(1, ws.max_row + 1):
                for c in range(1, ws.max_column + 1):
                    got = ws.cell(row=r, column=c)
                    exp = ref_sheet.cell(row=r, column=c)
                    assert got.value == exp.value, (r, c, got.value, exp.value)
                    assert got.data_type == exp.data_type, (r, c, got.data_type, exp.data_type)
                    assert got.number_format == exp.number_format, (r, c, got.number_format, exp.number_format)
                    assert got.font.name == exp.font.name
                    assert got.font.size == exp.font.size
                    assert got.font.bold == exp.font.bold
                    assert got.alignment.vertical == exp.alignment.vertical
                    assert bool(got.alignment.wrap_text) == bool(exp.alignment.wrap_text)
                    assert got.border.bottom.style == exp.border.bottom.style
        finally:
            ref_loaded.close()
    finally:
        wb.close()
