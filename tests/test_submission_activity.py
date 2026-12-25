"""Unit and browser coverage for the unified Submission Activity sub-dashboard."""

from __future__ import annotations

import time

import pandas as pd
import pytest
from playwright.sync_api import expect

from workflow_dashboard import theme
from workflow_dashboard.analytics import build_analytics
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.dashboard_content import (
    MISSING_SUBMITTER,
    SUBMISSION_ACTIVITY_NOTE,
)
from workflow_dashboard.charts.submissions import (
    build_staff_heatmap_figure as _build_staff_heatmap_figure,
    submitted_by_date_activity_views as _submitted_by_date_activity_views,
    submitted_by_workload_chart as _submitted_by_workload_chart,
)
from workflow_dashboard.dashboard_html import render_dashboard
from workflow_dashboard.dashboard_views import (
    ordered_submitters as _ordered_submitters,
)
from .browser_probes import install_browser_probes
from .test_dashboard_pdf import (
    _open,
    _select_tab,
)
from .test_dashboard_interactions import _settled

AS_OF = pd.Timestamp("2026-12-13T17:00:00Z")


def _multi_year_cases() -> pd.DataFrame:
    rows = [
        # Staff A: 3 cases (2 open — 1 backlog, 1 recent; 1 completed in 2025)
        {
            "record_id": "pkg-a-backlog",
            "item_label": "No-Rule Transcript Evaluation | Student A1 | College X",
            "step_name": "Transcript Evaluator",
            "status": "InProgress",
            "is_terminal": False,
            "owner": "Staff Member A",
            "submitted_at": "2026-11-20T15:00:00Z",
            "last_activity_at": "2026-11-25T15:00:00Z",
            "age_days": 23.0,
            "idle_days": 18.0,
        },
        {
            "record_id": "pkg-a-recent",
            "item_label": "International Transcript Evaluation | Student A2 | College Y",
            "step_name": "Faculty Evaluator - Initial Review",
            "status": "NeedsReview",
            "is_terminal": False,
            "owner": "staff  member a",
            "submitted_at": "2026-12-10T15:00:00Z",
            "last_activity_at": "2026-12-12T15:00:00Z",
            "age_days": 3.0,
            "idle_days": 1.0,
        },
        {
            "record_id": "pkg-a-done-2025",
            "item_label": "Transfer Credit Transcript Evaluation | Student A3 | College Z",
            "step_name": "End",
            "status": "Completed",
            "is_terminal": True,
            "owner": "Staff Member A",
            "submitted_at": "2025-09-15T15:00:00Z",
            "last_activity_at": "2025-09-20T15:00:00Z",
            "age_days": 454.0,
            "idle_days": 449.0,
        },
        # Staff B: 2 completed cases only (0 open)
        {
            "record_id": "pkg-b-done-1",
            "item_label": "No-Rule Transcript Evaluation | Student B1 | College X",
            "step_name": "End",
            "status": "Completed",
            "is_terminal": True,
            "owner": "Staff Member B",
            "submitted_at": "2026-12-05T15:00:00Z",
            "last_activity_at": "2026-12-07T15:00:00Z",
            "age_days": 8.0,
            "idle_days": 6.0,
        },
        {
            "record_id": "pkg-b-done-2",
            "item_label": "No-Rule Transcript Evaluation | Student B2 | College X",
            "step_name": "End",
            "status": "Completed",
            "is_terminal": True,
            "owner": "Staff Member B",
            "submitted_at": "2025-05-02T15:00:00Z",
            "last_activity_at": "2025-05-06T15:00:00Z",
            "age_days": 590.0,
            "idle_days": 586.0,
        },
        # Missing Name Data: 4 cases (higher count than Staff A, must still pin at bottom)
        *[
            {
                "record_id": f"pkg-missing-{i}",
                "item_label": f"No-Rule Transcript Evaluation | Student M{i} | College M",
                "step_name": "Transcript Evaluator" if i == 0 else "End",
                "status": "InProgress" if i == 0 else "Completed",
                "is_terminal": i != 0,
                "owner": None,
                "submitted_at": pd.NaT if i == 3 else f"2026-12-0{i + 1}T15:00:00Z",
                "last_activity_at": "2026-12-11T15:00:00Z",
                "age_days": 12.0 if i == 0 else pd.NA,
                "idle_days": 2.0,
            }
            for i in range(4)
        ],
    ]
    df = pd.DataFrame(rows)
    df["submitted_at"] = pd.to_datetime(df["submitted_at"], utc=True)
    df["last_activity_at"] = pd.to_datetime(df["last_activity_at"], utc=True)
    return df


def _render_report(tmp_path, df: pd.DataFrame | None = None):
    cases = _multi_year_cases() if df is None else df
    analytics = build_analytics(cases, config=DashboardConfig(), generated_at=AS_OF)
    path = tmp_path / "submission_activity.html"
    render_dashboard(
        df=cases,
        analytics=analytics,
        history=pd.DataFrame(),
        owner_history=pd.DataFrame(),
        output_path=path,
    )
    return analytics, path


def test_ordered_submitters_pins_missing_name_data_at_bottom() -> None:
    table = pd.DataFrame(
        {
            "owner": [MISSING_SUBMITTER, "Staff Member B", "Staff Member A"],
            "count": [50, 2, 10],
        }
    )
    assert _ordered_submitters(table) == [
        "Staff Member A",
        "Staff Member B",
        MISSING_SUBMITTER,
    ]


def test_stacked_volume_chart_anchors_open_left_and_pins_missing() -> None:
    from workflow_dashboard.dashboard_views import prepare_staff_volume

    df = _multi_year_cases()
    analytics = build_analytics(df, config=DashboardConfig(), generated_at=AS_OF)
    staff_volume = prepare_staff_volume(analytics, df)
    fig = _submitted_by_workload_chart(
        analytics.chart_tables["submitted_by_workload"],
        staff_volume=staff_volume,
    )

    assert fig.layout.barmode == "stack"
    assert fig.layout.barcornerradius == 4
    assert len(fig.data) == 2
    assert fig.data[0].name == "Open"
    assert fig.data[1].name == "Completed"
    assert fig.data[0].marker.color == theme.value("workload-staff")
    assert fig.data[1].marker.color == theme.value("status-bar-completed")
    assert list(fig.data[0].y) == ["Staff Member A", "Staff Member B", MISSING_SUBMITTER]
    assert list(fig.data[0].x) == [2, 0, 1]
    assert list(fig.data[1].x) == [1, 2, 3]
    assert [list(row) for row in fig.data[0].customdata] == [
        ["Staff Member A", "3", "2", "1", "1", "33.3%"],
        ["Staff Member B", "2", "0", "2", "0", "22.2%"],
        [MISSING_SUBMITTER, "4", "1", "3", "1", "44.4%"],
    ]
    assert fig.layout.yaxis.autorange == "reversed"
    annotation_texts = [ann.text for ann in fig.layout.annotations]
    assert annotation_texts == ["3 · 33.3%", "2 · 22.2%", "4 · 44.4%"]
    # Dashed hairline separates named submitters from Missing Name Data
    assert len(fig.layout.shapes) == 1
    assert fig.layout.shapes[0].y0 == 1.5


def test_heatmap_views_keep_fixed_row_order_and_period_granularities() -> None:
    df = _multi_year_cases()
    analytics = build_analytics(df, config=DashboardConfig(), generated_at=AS_OF)
    order = _ordered_submitters(analytics.chart_tables["submitted_by_workload"])
    views, summaries, default_key = _submitted_by_date_activity_views(
        analytics.chart_tables["submitted_by_date_activity"],
        staff_order=order,
        generated_at=AS_OF,
    )

    assert list(views) == ["all", "2026", "2025", "recent_30d"]
    assert default_key == "2026"
    for key, fig in views.items():
        assert list(fig.data[0].y) == order, key
        assert fig.layout.yaxis.autorange == "reversed"
        assert fig.data[0].showscale is False
        assert fig.layout.shapes[0].y0 == 1.5

    # 2026 monthly view has <= 18 columns -> 11px cell annotations + Totals
    fig_2026 = views["2026"]
    assert fig_2026.data[0].meta["granularity"] == "monthly"
    assert fig_2026.data[0].meta["min_width"] == 720
    assert any(ann.text == "<b>Total</b>" for ann in fig_2026.layout.annotations)
    cell_anns_2026 = [ann for ann in fig_2026.layout.annotations if ann.xref == "x"]
    assert len(cell_anns_2026) == 4  # 4 nonzero (staff, month) cells in 2026
    assert all(ann.font.size == theme.number("chart-small-label-size") for ann in cell_anns_2026)
    assert "6 submissions" in summaries["2026"]

    # Last 30 days view has 30 zero-filled daily columns with direct cell numbers
    fig_30d = views["recent_30d"]
    assert fig_30d.data[0].meta["granularity"] == "daily"
    assert len(fig_30d.data[0].x) == 30
    assert fig_30d.data[0].meta["min_width"] >= 720
    assert fig_30d.data[0].customdata[0][-1][1] == "2026-12-13"
    cell_anns_30d = [ann for ann in fig_30d.layout.annotations if ann.xref == "x"]
    assert len(cell_anns_30d) == 6  # 6 nonzero (staff, day) cells in last 30 days
    assert all(ann.font.size == theme.number("chart-dense-label-size") for ann in cell_anns_30d)
    assert all(ann.text != "0" for ann in cell_anns_30d)
    assert "6 submissions" in summaries["recent_30d"]

    # All years across 2025-05..2026-12 has 20 monthly columns -> consistent direct cell numbers
    fig_all = views["all"]
    assert len(fig_all.data[0].x) == 20
    assert fig_all.data[0].meta["min_width"] >= 720
    cell_anns_all = [ann for ann in fig_all.layout.annotations if ann.xref == "x"]
    assert len(cell_anns_all) == 6  # 6 nonzero (staff, month) cells across 2025-2026
    assert all(ann.font.size == theme.number("chart-dense-label-size") for ann in cell_anns_all)
    # 6 cell annotations + Total header + 3 row totals = 10 annotations
    assert len(fig_all.layout.annotations) == 10


def test_submission_activity_exclusion_note_and_empty_state(tmp_path) -> None:
    _, path = _render_report(tmp_path)
    markup = path.read_text(encoding="utf-8")
    assert "1 case excluded for missing or invalid submission dates" in markup
    assert 'class="staff-metric-note" role="note"' in markup
    assert SUBMISSION_ACTIVITY_NOTE in markup
    assert markup.index('class="staff-metric-note"') < markup.index('class="staff-grid"')

    empty_df = _multi_year_cases().iloc[:0]
    _, empty_path = _render_report(tmp_path / "empty", df=empty_df)
    empty_markup = empty_path.read_text(encoding="utf-8")
    assert 'id="staff-volume-inspect"' not in empty_markup
    assert "No data available" in empty_markup
    assert 'class="staff-metric-note" role="note"' in empty_markup
    assert SUBMISSION_ACTIVITY_NOTE in empty_markup


@pytest.mark.parametrize("width", [1440, 390])
def test_submission_activity_interactions_and_responsive_layout(
    page, cached_staff_report_path, width
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    _open(page, cached_staff_report_path)
    _select_tab(page, "staff-panel")
    _settled(page)

    note = page.locator("#staff-panel .staff-metric-note")
    expect(note).to_be_visible()
    expect(note).to_contain_text(SUBMISSION_ACTIVITY_NOTE)
    note_box = note.bounding_box()
    grid_box = page.locator("#staff-panel .staff-grid").bounding_box()
    assert note_box is not None and grid_box is not None
    assert note_box["y"] + note_box["height"] <= grid_box["y"] + 1
    expect(page.locator("#plot-submitted-by-workload")).to_be_visible()
    expect(page.locator("#plot-submitted-by-date-activity")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    # Inspect open cases via keyboard-accessible dropdown
    select = page.locator("#staff-volume-inspect")
    expect(select).to_be_visible()
    select.select_option("Staff Member A")
    drilldown = page.locator("#staff-volume-drilldown")
    expect(drilldown).to_be_visible()
    expect(page.locator("#staff-volume-drilldown-title")).to_have_text("Staff Member A")
    expect(page.locator("#staff-volume-drilldown-rows tr")).to_have_count(2)

    # Filter to backlog cases (>7 days)
    backlog_btn = page.locator('[data-staff-filter="backlog"]')
    backlog_btn.click()
    expect(backlog_btn).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#staff-volume-drilldown-rows tr")).to_have_count(1)
    expect(page.locator("#staff-volume-drilldown-rows")).to_contain_text("pkg-a-backlog")

    # Close restores focus to the dropdown
    page.locator("#staff-volume-drilldown-clear").click()
    expect(drilldown).to_be_hidden()
    expect(select).to_have_value("")

    # Period switcher updates heatmap, summary, and View data table
    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    assert group.locator("button").all_text_contents() == [
        "All years",
        "2026",
        "2025",
        "Last 30 days",
    ]
    expect(group.get_by_role("button", name="2026", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )

    disclosure = page.locator('[data-chart-data="plot-submitted-by-date-activity"]')
    disclosure.locator("summary").click()
    expect(disclosure.locator("tbody tr:visible")).to_have_count(4)

    def _assert_heatmap_cell_labels_clean(expected_cell_count: int) -> None:
        result = page.locator("#plot-submitted-by-date-activity").evaluate(
            """plot => {
              const annotations = Array.from(plot.querySelectorAll('.infolayer .annotation'));
              const cellBoxes = annotations
                .map(node => ({
                  text: (node.textContent || '').trim(),
                  rect: node.getBoundingClientRect(),
                }))
                .filter(item => item.text && item.text !== 'Total' && item.rect.width > 0);
              const totalCount = plot.data[0].y.length;
              const cells = cellBoxes.slice(0, cellBoxes.length - totalCount);
              let overlaps = 0;
              for (let i = 0; i < cells.length; i++) {
                for (let j = i + 1; j < cells.length; j++) {
                  const a = cells[i].rect, b = cells[j].rect;
                  if (a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top) {
                    overlaps++;
                  }
                }
              }
              const scroller = plot.closest('.scrollable-chart');
              return {
                cellCount: cells.length,
                overlaps,
                widthDelta: Math.abs(plot._fullLayout.width - plot.clientWidth),
                scrollerOverflows: scroller ? scroller.scrollWidth > scroller.clientWidth + 1 : false,
              };
            }"""
        )
        assert result["cellCount"] == expected_cell_count
        assert result["overlaps"] == 0
        assert result["widthDelta"] < 2
        return result

    _assert_heatmap_cell_labels_clean(4)

    group.get_by_role("button", name="Last 30 days", exact=True).click()
    expect(group.get_by_role("button", name="Last 30 days", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(
        page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')
    ).to_contain_text("6 submissions")
    assert page.locator("#plot-submitted-by-date-activity").evaluate(
        "plot => plot.data[0].x.length"
    ) == 30
    res_30d = _assert_heatmap_cell_labels_clean(6)
    if width >= 1440:
        assert not res_30d["scrollerOverflows"]
    expect(disclosure.locator("tbody tr:visible")).to_have_count(6)

    group.get_by_role("button", name="All years", exact=True).click()
    expect(group.get_by_role("button", name="All years", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(
        page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')
    ).to_contain_text("8 submissions")
    _assert_heatmap_cell_labels_clean(6)
    expect(disclosure.locator("tbody tr:visible")).to_have_count(6)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_staff_counts_and_activity_summaries_exclude_missing_names() -> None:
    from workflow_dashboard.dashboard_sections import (
        staff_volume_count_pill as _staff_volume_count_pill,
    )

    # Count pill: no missing (singular & plural), with missing (zero, singular, plural), empty
    assert _staff_volume_count_pill(pd.DataFrame(columns=["owner", "count"])) == "0 cases"
    assert (
        _staff_volume_count_pill(pd.DataFrame({"owner": ["Alex Smith"], "count": [2]}))
        == "1 submitter · 2 cases"
    )
    assert (
        _staff_volume_count_pill(
            pd.DataFrame({"owner": ["Alex Smith", "Morgan Lee"], "count": [2, 3]})
        )
        == "2 submitters · 5 cases"
    )
    assert (
        _staff_volume_count_pill(pd.DataFrame({"owner": [MISSING_SUBMITTER], "count": [3]}))
        == "0 named submitters · 3 cases"
    )
    assert (
        _staff_volume_count_pill(
            pd.DataFrame({"owner": ["Alex Smith", MISSING_SUBMITTER], "count": [2, 3]})
        )
        == "1 named submitter · 5 cases"
    )
    assert (
        _staff_volume_count_pill(
            pd.DataFrame(
                {"owner": ["Alex Smith", "Morgan Lee", MISSING_SUBMITTER], "count": [2, 1, 3]}
            )
        )
        == "2 named submitters · 6 cases"
    )

    # Multi-year activity summaries exclude Missing Name Data from active submitter counts
    df = _multi_year_cases()
    analytics = build_analytics(df, config=DashboardConfig(), generated_at=AS_OF)
    order = _ordered_submitters(analytics.chart_tables["submitted_by_workload"])
    _, summaries, _ = _submitted_by_date_activity_views(
        analytics.chart_tables["submitted_by_date_activity"],
        staff_order=order,
        generated_at=AS_OF,
    )
    assert "6 submissions · 2 active named submitters" in summaries["2026"]
    assert "2 submissions · 2 active submitters" in summaries["2025"]
    assert "8 submissions · 2 active named submitters" in summaries["all"]
    assert "6 submissions · 2 active named submitters" in summaries["recent_30d"]

    # Period with no recent activity (all submissions older than 30 days)
    older = df.loc[df["submitted_at"].notna()].copy()
    older["submitted_at"] = AS_OF - pd.Timedelta(days=60)
    older_analytics = build_analytics(older, config=DashboardConfig(), generated_at=AS_OF)
    _, older_summaries, _ = _submitted_by_date_activity_views(
        older_analytics.chart_tables["submitted_by_date_activity"],
        staff_order=_ordered_submitters(older_analytics.chart_tables["submitted_by_workload"]),
        generated_at=AS_OF,
    )
    assert older_summaries["recent_30d"] == "0 submissions in the last 30 days"


def test_five_case_acceptance_reproducer_and_all_missing_end_to_end(page, tmp_path) -> None:
    def _make_cases(owners: list[object]) -> pd.DataFrame:
        rows = [
            {
                "record_id": f"repro-{idx}",
                "item_label": f"No-Rule Transcript Evaluation | Student {idx} | College X",
                "step_name": "Transcript Evaluator",
                "status": "InProgress",
                "is_terminal": False,
                "owner": owner,
                "submitted_at": AS_OF - pd.Timedelta(days=15 - idx),
                "last_activity_at": AS_OF - pd.Timedelta(days=4),
                "age_days": float(15 - idx),
                "idle_days": 4.0,
            }
            for idx, owner in enumerate(owners, start=1)
        ]
        return pd.DataFrame(rows)

    # Part 1: Five open observations — two spellings of Alex Smith, three blank names.
    five_cases = _make_cases(["Alex Smith", "  alex   smith ", None, "", "   "])
    _, path = _render_report(tmp_path / "five", df=five_cases)
    _open(page, path)

    # Open workload chart pins Missing Name Data (3) below Alex Smith (2).
    _select_tab(page, "operations-panel")
    owner_y = page.locator("#plot-owner-workload").evaluate("p => p.data[0].y")
    assert owner_y == ["Alex Smith", MISSING_SUBMITTER]
    owner_x = page.locator("#plot-owner-workload").evaluate("p => Array.from(p._fullData[0].x)")
    assert owner_x == [2, 3]

    # Submission Activity: 1 named submitter, 5 submissions, 1 active named submitter, Missing last.
    _select_tab(page, "staff-panel")
    expect(page.locator("#staff-volume-card .card-count-pill")).to_have_text(
        "1 named submitter · 5 cases"
    )
    expect(
        page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')
    ).to_contain_text("5 submissions · 1 active named submitter")
    vol_y = page.locator("#plot-submitted-by-workload").evaluate("p => p.data[0].y")
    assert vol_y == ["Alex Smith", MISSING_SUBMITTER]
    # Missing Name Data remains selectable in staff drilldown.
    page.locator("#staff-volume-inspect").select_option(MISSING_SUBMITTER)
    expect(page.locator("#staff-volume-drilldown-rows tr")).to_have_count(3)

    # Observations: one Alex Smith option matching 2 cases; Review all observations restores 5 of 5.
    _select_tab(page, "exceptions-panel")
    owner_select = page.get_by_label("Submitter", exact=True)
    assert owner_select.locator("option").evaluate_all("opts => opts.map(o => o.value)") == [
        "",
        "Alex Smith",
        MISSING_SUBMITTER,
    ]
    owner_select.select_option("Alex Smith")
    expect(page.locator(".observation-table tbody tr:visible")).to_have_count(2)
    expect(page.locator("#problem-rows-table .table-summary")).to_have_text(
        "Showing 2 of 5 observations"
    )

    _select_tab(page, "overview-panel")
    page.locator('.overview-action[href="#problem-rows-table"]').click()
    expect(page.locator("#exceptions-panel")).to_be_visible()
    expect(page.locator("#problem-rows-table")).to_be_focused()
    expect(page.locator(".observation-table tbody tr:visible")).to_have_count(5)
    expect(page.locator("#problem-rows-table .table-summary")).to_have_text(
        "Showing 5 of 5 observations"
    )

    # Part 2: Only blank names — expect 0 named submitters with all 3 cases still available.
    all_blank = _make_cases([None, "", "   "])
    _, blank_path = _render_report(tmp_path / "blank", df=all_blank)
    _open(page, blank_path)
    _select_tab(page, "staff-panel")
    expect(page.locator("#staff-volume-card .card-count-pill")).to_have_text(
        "0 named submitters · 3 cases"
    )
    expect(
        page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')
    ).to_contain_text("3 submissions · 0 active named submitters")
    page.locator("#staff-volume-inspect").select_option(MISSING_SUBMITTER)
    expect(page.locator("#staff-volume-drilldown-rows tr")).to_have_count(3)
    _select_tab(page, "exceptions-panel")
    expect(page.locator(".observation-table tbody tr:visible")).to_have_count(3)


def test_prepared_staff_views_reconcile_periods_and_preserve_inputs() -> None:
    from workflow_dashboard.dashboard_views import (
        prepare_staff_activity,
        prepare_staff_volume,
    )

    df = _multi_year_cases()
    # Use a filtered, nonconsecutive index to ensure row identity is preserved.
    df.index = pd.Index([10, 25, 31, 44, 58, 70, 81, 92, 105])
    df.attrs["source_tag"] = "preserved"
    original_df = df.copy(deep=True)
    analytics = build_analytics(df, config=DashboardConfig(), generated_at=AS_OF)

    volume = prepare_staff_volume(analytics, df)
    activity = prepare_staff_activity(
        analytics.chart_tables["submitted_by_date_activity"],
        staff_order=volume.staff_order,
        generated_at=AS_OF,
        total_report_cases=int(analytics.snapshot_metrics["total_records"]),
    )

    assert volume.staff_order == ["Staff Member A", "Staff Member B", MISSING_SUBMITTER]
    assert volume.total_cases == 9
    assert volume.open_total == 3
    assert volume.completed_total == 6
    assert volume.named_submitter_count == 2
    assert volume.has_missing_submitter is True
    assert activity.dated_submissions == 8
    assert activity.excluded_dated == 1

    # Reconcile every period's matrix totals with the corresponding nonzero disclosure rows.
    for key, period in activity.periods.items():
        matrix_total = sum(sum(row) for row in period.count_rows)
        if key == "recent_30d":
            table_rows = [r for r in activity.disclosure_rows if r.period_kind == "recent_30d"]
        elif key == "all":
            table_rows = [r for r in activity.disclosure_rows if r.period_kind == "monthly"]
        else:
            table_rows = [
                r
                for r in activity.disclosure_rows
                if r.period_kind == "monthly" and r.year == key
            ]
        assert sum(r.count for r in table_rows) == matrix_total
        assert f"{matrix_total:,} submission" in period.summary

    pd.testing.assert_frame_equal(df, original_df)
    assert df.attrs == {"source_tag": "preserved"}


def test_staff_drilldown_uses_shared_open_case_rows_with_canonical_owners(tmp_path) -> None:
    import json

    from workflow_dashboard.dashboard_views import (
        prepare_open_case_rows,
        prepare_staff_volume,
    )

    df = _multi_year_cases()
    # Nonconsecutive index plus a completed-case spelling that must govern the open case.
    df.index = pd.Index([11, 22, 33, 44, 55, 66, 77, 88, 99])
    df.loc[11, "owner"] = "staff member a"
    analytics = build_analytics(df, config=DashboardConfig(), generated_at=AS_OF)
    staff_volume = prepare_staff_volume(analytics, df)
    rows = prepare_open_case_rows(analytics, staff_volume=staff_volume, df=df)

    assert len(rows) == staff_volume.open_total == 3
    by_id = {row.record_id: row for row in rows}
    assert by_id["pkg-a-recent"].owner == "Staff Member A"
    assert by_id["pkg-a-recent"].is_backlog is False
    assert by_id["pkg-a-backlog"].owner == "Staff Member A"
    assert by_id["pkg-a-backlog"].is_backlog is True
    assert by_id["pkg-missing-0"].owner == MISSING_SUBMITTER
    assert by_id["pkg-missing-0"].is_backlog is True

    _, report_path = _render_report(tmp_path, df=df)
    markup = report_path.read_text(encoding="utf-8")
    assert markup.count('id="open-case-drilldown-data"') == 1
    assert 'id="staff-volume-drilldown-data"' not in markup
    shared_payload = json.loads(
        markup.split('id="open-case-drilldown-data">')[1].split("</script>")[0]
    )
    assert shared_payload == [row.to_dict() for row in rows]
    for summary_row in staff_volume.rows:
        matching = [item for item in shared_payload if item["owner"] == summary_row.owner]
        assert len(matching) == summary_row.open_count
        assert sum(1 for item in matching if item["is_backlog"]) == summary_row.backlog_count


def test_shared_drilldowns_keep_independent_state_across_tabs_and_print(
    page, cached_staff_report_path
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    _open(page, cached_staff_report_path)

    # Open Evaluation Types drilldown for No-Rule (1 open, 1 backlog) and switch to Backlog filter.
    _select_tab(page, "evaluation-types-panel")
    _settled(page)
    eval_trigger = page.locator('.eval-type-trigger[data-eval-type="No-Rule"]')
    eval_trigger.click()
    eval_drilldown = page.locator("#evaluation-type-drilldown")
    expect(eval_drilldown).to_be_visible()
    page.locator('[data-eval-filter="backlog"]').click()
    expect(page.locator('[data-eval-filter="backlog"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#evaluation-type-drilldown-rows tr")).to_have_count(2)

    # Switch to Submission Activity and open Staff Member A (2 open, 1 backlog): filter starts on "all".
    _select_tab(page, "staff-panel")
    _settled(page)
    select = page.locator("#staff-volume-inspect")
    select.select_option("Staff Member A")
    staff_drilldown = page.locator("#staff-volume-drilldown")
    expect(staff_drilldown).to_be_visible()
    expect(page.locator('[data-staff-filter="all"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#staff-volume-drilldown-rows tr")).to_have_count(2)

    # Toggle Staff backlog filter independently, navigate away and back to both panels.
    page.locator('[data-staff-filter="backlog"]').click()
    expect(page.locator('[data-staff-filter="backlog"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#staff-volume-drilldown-rows tr")).to_have_count(1)

    _select_tab(page, "overview-panel")
    _select_tab(page, "evaluation-types-panel")
    _settled(page)
    expect(eval_drilldown).to_be_visible()
    expect(page.locator('[data-eval-filter="backlog"]')).to_have_attribute("aria-pressed", "true")

    # Print keeps both open drilldowns visible.
    page.emulate_media(media="print")
    expect(eval_drilldown).to_be_visible()
    expect(staff_drilldown).to_be_visible()
    page.emulate_media(media="screen")

    # Close Evaluation drilldown restores focus to its trigger.
    page.locator("#evaluation-type-drilldown-clear").click()
    expect(eval_drilldown).to_be_hidden()
    assert page.evaluate("document.activeElement?.dataset?.evalType") == "No-Rule"

    # Staff drilldown stays open until closed, and closing restores focus to the dropdown.
    _select_tab(page, "staff-panel")
    _settled(page)
    expect(staff_drilldown).to_be_visible()
    page.locator("#staff-volume-drilldown-clear").click()
    expect(staff_drilldown).to_be_hidden()
    assert page.evaluate("document.activeElement?.id") == "staff-volume-inspect"


def test_staff_heatmap_resize_rejection_commits_period_and_recovers_layout(
    page, cached_staff_report_path
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    install_browser_probes(page, clock=True)
    _open(page, cached_staff_report_path)
    _select_tab(page, "staff-panel")
    _settled(page)

    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    plot = page.locator("#plot-submitted-by-date-activity")
    summary = page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')
    disclosure = page.locator('[data-chart-data="plot-submitted-by-date-activity"]')
    disclosure.locator("summary").click()

    initial_summary = summary.inner_text()
    assert "Peak Dec 2026 (5)" in initial_summary
    expect(disclosure.locator("tbody tr:visible")).to_have_count(4)
    # Wait for ResizeObserver from expanding View data to settle before arming the resize failure.
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    # Reject ONLY resize after Plotly.react succeeds on 2026 -> Last 30 days.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('resize', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'resize failed', once: false })"
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('[aria-label=\"Period for Cases submitted by staff and date\"]').getAttribute('aria-busy') === null"
    )

    # Period data, width, button, summary, and disclosure rows must all agree on Last 30 days.
    state = plot.evaluate(
        """p => ({
          xLength: p.data[0].x.length,
          lastDate: p.data[0].customdata[0][p.data[0].customdata[0].length - 1][1],
          minWidth: p.dataset.minWidth || '',
          cssWidth: p.style.getPropertyValue('--plot-min-width'),
          pdfReady: p.dataset.pdfReady,
          layoutDirty: p.dataset.layoutDirty || '',
        })"""
    )
    assert state["xLength"] == 30
    assert state["lastDate"] == "2026-12-13"
    assert state["minWidth"] == "1036"
    assert state["cssWidth"] == "1036px"
    assert state["pdfReady"] == "false"
    assert state["layoutDirty"] == "true"
    expect(group.get_by_role("button", name="Last 30 days", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(group.get_by_role("button", name="2026", exact=True)).to_have_attribute(
        "aria-pressed", "false"
    )
    assert "Peak Dec 2026" not in summary.inner_text()
    expect(disclosure.locator("tbody tr:visible")).to_have_count(6)
    assert group.locator('[role="status"]').inner_text().strip() != ""

    # While layout resize remains broken, Save PDF refuses export safely.
    page.locator("#save-pdf").click()
    expect(page.locator("#pdf-export-status")).to_have_class("pdf-export-status is-error")
    assert page.evaluate("window.printCalls") == 0
    expect(page.locator("#save-pdf")).to_be_enabled()

    # Clear the resize fault: switching away and returning retries layout automatically and restores readiness.
    page.evaluate("() => window.__dashboardProbe.plotly.clearRules('resize')")
    _select_tab(page, "overview-panel")
    _select_tab(page, "staff-panel")
    _settled(page)
    page.wait_for_function(
        "() => document.getElementById('plot-submitted-by-date-activity').dataset.pdfReady === 'true'"
    )
    assert group.locator('[role="status"]').inner_text().strip() == ""

    # Reversing to 2026 clears the wide min-width setting cleanly.
    group.get_by_role("button", name="2026", exact=True).click()
    expect(group.get_by_role("button", name="2026", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    reverted = plot.evaluate(
        """p => ({
          minWidth: p.dataset.minWidth || '',
          cssWidth: p.style.getPropertyValue('--plot-min-width'),
          pdfReady: p.dataset.pdfReady,
        })"""
    )
    assert reverted == {"minWidth": "", "cssWidth": "", "pdfReady": "true"}
    assert "Peak Dec 2026 (5)" in summary.inner_text()
    expect(disclosure.locator("tbody tr:visible")).to_have_count(4)
    # Wait for ResizeObserver from collapsing View data rows to settle before arming the resize timeout.
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    # Second failure path: initial resize times out, replacement newPlot succeeds, then
    # replacement resize rejects -> Last 30 days UI/data/table/width must all commit coherently
    # with layoutDirty='true' (never leaving 30-day data under the 2026 heading).
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.setRule('resize', 'plot-submitted-by-date-activity', { mode: 'never' });
          window.__dashboardProbe.plotly.setRule('resize', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'recovery resize failed', once: false });
        }"""
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function("() => window.__dashboardProbe.clock.pendingTimers().length > 0")
    page.evaluate("() => window.__dashboardProbe.clock.advance(16000)")
    page.wait_for_function(
        "() => document.querySelector('[aria-label=\"Period for Cases submitted by staff and date\"]').getAttribute('aria-busy') === null"
    )
    second_state = plot.evaluate(
        """p => ({
          xLength: p.data[0].x.length,
          lastDate: p.data[0].customdata[0][p.data[0].customdata[0].length - 1][1],
          minWidth: p.dataset.minWidth || '',
          cssWidth: p.style.getPropertyValue('--plot-min-width'),
          confirmedPeriod: p.dataset.confirmedPeriod || '',
          pdfReady: p.dataset.pdfReady,
          layoutDirty: p.dataset.layoutDirty || '',
          periodError: p.dataset.periodError || '',
        })"""
    )
    assert second_state == {
        "xLength": 30,
        "lastDate": "2026-12-13",
        "minWidth": "1036",
        "cssWidth": "1036px",
        "confirmedPeriod": "recent_30d",
        "pdfReady": "false",
        "layoutDirty": "true",
        "periodError": "",
    }
    expect(group.get_by_role("button", name="Last 30 days", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(group.get_by_role("button", name="2026", exact=True)).to_have_attribute(
        "aria-pressed", "false"
    )
    assert "Peak Dec 2026" not in summary.inner_text()
    expect(disclosure.locator("tbody tr:visible")).to_have_count(6)
    assert group.locator('[role="status"]').inner_text().strip() != ""

    # Print stays safely blocked while replacement layout is still dirty.
    page.locator("#save-pdf").click()
    expect(page.locator("#pdf-export-status")).to_have_class("pdf-export-status is-error")
    assert page.evaluate("window.printCalls") == 0

    # Once resize works again, switching away and returning recovers layout and allows 14-image print.
    page.evaluate("() => window.__dashboardProbe.plotly.clearRules('resize')")
    _select_tab(page, "overview-panel")
    _select_tab(page, "staff-panel")
    _settled(page)
    page.wait_for_function(
        "() => document.getElementById('plot-submitted-by-date-activity').dataset.pdfReady === 'true'"
    )
    assert group.locator('[role="status"]').inner_text().strip() == ""
    page.locator("#save-pdf").click()
    page.wait_for_function("() => window.printCalls === 1")
    assert page.locator(".pdf-chart").count() == 14
    capture = page.evaluate(
        "() => window.__dashboardProbe.plotly.imageCaptures.filter(c => c.plotId === 'plot-submitted-by-date-activity').pop()"
    )
    assert capture["selectedPeriod"] == "recent_30d"
    assert capture["xLength"] == 30
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")


def test_staff_heatmap_failed_react_rolls_back_and_withholds_ready_when_rollback_fails(
    page, cached_staff_report_path
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    install_browser_probes(page)
    _open(page, cached_staff_report_path)
    _select_tab(page, "staff-panel")
    _settled(page)

    group = page.locator('[aria-label="Period for Cases submitted by staff and date"]')
    plot = page.locator("#plot-submitted-by-date-activity")
    summary = page.locator('[data-trend-summary="plot-submitted-by-date-activity"]')

    # 1. Partial mutation followed by rejection restores previous 2026 figure and width.
    page.evaluate(
        "() => window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'reject', afterCall: true, message: 'partial fail' })"
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('[aria-label=\"Period for Cases submitted by staff and date\"]').getAttribute('aria-busy') === null"
    )
    restored = plot.evaluate(
        """p => ({
          xLength: p.data[0].x.length,
          minWidth: p.dataset.minWidth || '',
          cssWidth: p.style.getPropertyValue('--plot-min-width'),
          pdfReady: p.dataset.pdfReady,
        })"""
    )
    assert restored["xLength"] != 30
    assert restored["minWidth"] == ""
    assert restored["cssWidth"] == ""
    assert restored["pdfReady"] == "true"
    expect(group.get_by_role("button", name="2026", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    assert "Peak Dec 2026 (5)" in summary.inner_text()
    assert group.locator('[role="status"]').inner_text().strip() != ""

    # 2. Failed rollback must NOT set pdfReady='true' and must keep retry possible.
    page.evaluate(
        """() => {
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'reject', afterCall: true, message: 'update fail' });
          window.__dashboardProbe.plotly.setRule('react', 'plot-submitted-by-date-activity', { mode: 'reject', message: 'rollback fail' });
        }"""
    )
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('[aria-label=\"Period for Cases submitted by staff and date\"]').getAttribute('aria-busy') === null"
    )
    assert plot.evaluate("p => p.dataset.pdfReady") == "false"
    assert group.locator('[role="status"]').inner_text().strip() != ""

    # Retry succeeds and restores coherent readiness.
    group.get_by_role("button", name="Last 30 days", exact=True).click()
    expect(group.get_by_role("button", name="Last 30 days", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    assert plot.evaluate("p => p.dataset.pdfReady") == "true"
    assert plot.evaluate("p => p.data[0].x.length") == 30
    assert group.locator('[role="status"]').inner_text().strip() == ""


def test_build_staff_heatmap_figure_batches_annotations_linearly() -> None:
    staff_order = [f"Staff Member {idx:02d}" for idx in range(15)]
    col_labels = [f"M{col:02d}" for col in range(36)]
    col_hover_labels = [f"Month {col:02d}" for col in range(36)]
    count_rows = [
        [1 if (row_i == 0 and col_i == 0) else (row_i + 1) * (col_i + 1) for col_i in range(36)]
        for row_i in range(15)
    ]

    started = time.perf_counter()
    fig = _build_staff_heatmap_figure(
        count_rows,
        col_labels,
        col_hover_labels,
        staff_order,
        period_label="All years",
        granularity="monthly",
        x_title="Month",
    )
    elapsed = time.perf_counter() - started

    # 15 * 36 nonzero cell annotations + 1 Total header + 15 row totals = 556.
    assert len(fig.layout.annotations) == 15 * 36 + 1 + 15
    assert elapsed < 1.0
    cell_anns = [ann for ann in fig.layout.annotations if ann.xref == "x"]
    assert len(cell_anns) == 15 * 36
    # Low-intensity cell keeps dark TEXT; peak cell switches to light on-accent text.
    assert cell_anns[0].text == "1"
    assert cell_anns[0].font.color == theme.value("text")
    assert cell_anns[-1].text == f"{15 * 36:,}"
    assert cell_anns[-1].font.color == theme.value("on-accent")
    total_header = fig.layout.annotations[15 * 36]
    assert total_header.text == "<b>Total</b>"
    row_total_anns = list(fig.layout.annotations[15 * 36 + 1 :])
    assert [ann.text for ann in row_total_anns] == [
        f"<b>{sum(row):,}</b>" for row in count_rows
    ]
