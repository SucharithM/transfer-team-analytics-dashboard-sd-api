import pandas as pd

from workflow_dashboard import theme
from workflow_dashboard.dashboard_content import WORKFLOW_STEP_ORDER

from workflow_dashboard.charts.common import category_color as _category_color
from workflow_dashboard.charts.submissions import (
    submitted_by_date_heatmap as _submitted_by_date_heatmap,
)
from workflow_dashboard.charts.workload import (
    bar_chart as _bar_chart,
    workload_bar_chart as _workload_bar_chart,
)
from workflow_dashboard.charts.aging import aging_by_step_chart as _aging_by_step_chart


def test_staff_category_charts_use_the_standard_roster_palette() -> None:
    roster = (
        "Staff Member A",
        "Staff Member B",
        "Staff Member C",
        "Staff Member D",
        "Staff Member E",
        "Staff Member F",
        "Staff Member G",
        "Staff Member H",
    )
    table = pd.DataFrame(
        {
            "owner": list(reversed(roster)),
            "count": range(1, len(roster) + 1),
        }
    )

    assert _category_color(
        "Staff Member E",
        "staff",
        category_order=roster,
    ) == theme.value("category-5")
    assert _category_color(
        " Staff  Member E ",
        "staff",
        category_order=tuple(reversed(roster[:5])),
    ) == theme.value("category-1")
    assert _category_color(
        "New Colleague",
        "staff",
        category_order=(*roster[:4], "New Colleague"),
    ) == theme.value("category-5")
    assert _category_color(
        "Staff Member A",
        "staff",
        category_order=roster,
    ) == theme.value("category-1")

    bar = _bar_chart(
        table,
        "owner",
        "count",
        "Submission volume",
        "Records",
        color_dimension="staff",
        category_order=roster,
    )
    bar_colors = dict(zip(bar.data[0].y, bar.data[0].marker.color))
    expected_colors = dict(zip(roster, (
        "#aed6f1", "#a9dfbf", "#c9b8e8", "#fac9a6",
        "#f9e4a0", "#f4b8c1", "#b8cce0", "#b2e4d8",
    )))
    assert bar_colors == expected_colors

    workload = _workload_bar_chart(
        table,
        "owner",
        "count",
        "Open cases by submitter",
        value_label="Open cases",
        color_dimension="staff_uniform",
        category_order=roster,
    )
    assert list(workload.data[0].marker.color) == list(
        theme.generate_shades(theme.value("workload-staff"), len(roster))
    )
    assert theme.value("role-transcript") == theme.value("workload-staff")
    assert theme.value("status-bar-progress") != theme.value("role-transcript")
    assert theme.value("status-bar-progress") != theme.value("workload-staff")


def test_workflow_step_role_colors_match_across_overview_workload_and_aging_bars() -> None:
    table = pd.DataFrame({
        "step_name": WORKFLOW_STEP_ORDER,
        "count": [2, 6, 3, 1, 5, 4],
        "age_days": [7, 3, 2, 9, 1, 5],
    })
    workload = _workload_bar_chart(
        table, "step_name", "count", "Current open cases", color_dimension="workflow_role"
    )
    overview = _bar_chart(
        table, "step_name", "count", "Open cases", "Cases",
        color_dimension="workflow_role", largest_first=True,
    )
    aging = _aging_by_step_chart(table)

    expected_transcript = list(theme.generate_shades(theme.value("role-transcript"), 4))
    expected_faculty = list(theme.generate_shades(theme.value("role-faculty"), 2))

    workload_colors = dict(zip(
        (label.replace("<br>", " ") for label in workload.data[0].y),
        workload.data[0].marker.color,
    ))
    overview_colors = dict(zip(
        (label.replace("<br>", " ") for label in overview.data[0].y),
        overview.data[0].marker.color,
    ))
    assert workload_colors == overview_colors

    for chart, raw_labels in (
        (workload, [label.replace("<br>", " ") for label in workload.data[0].y]),
        (overview, [label.replace("<br>", " ") for label in overview.data[0].y]),
        (aging, list(aging.data[0].y)),
    ):
        colors = list(chart.data[0].marker.color)
        transcript_colors = [
            color for label, color in zip(raw_labels, colors)
            if label.startswith("Transcript Evaluator")
        ]
        faculty_colors = [
            color for label, color in zip(raw_labels, colors)
            if label.startswith("Faculty Evaluator")
        ]
        assert transcript_colors == expected_transcript
        assert faculty_colors == expected_faculty
        assert chart.data[0].marker.line.width == 0


def test_staff_heatmap_keeps_shared_blue_intensity_scale() -> None:
    table = pd.DataFrame(
        {
            "owner": ["Staff Member E", "Staff Member A"],
            "submitted_date": ["2026-07-29", "2026-07-29"],
            "count": [12, 5],
        }
    )

    heatmap = _submitted_by_date_heatmap(table)
    colorscale = [color for _, color in heatmap.data[0].colorscale]
    assert colorscale == [
        theme.value("matrix-empty"),
        theme.value("heatmap-step-1"),
        theme.value("heatmap-step-2"),
        theme.value("heatmap-step-3"),
        theme.value("heatmap-step-4"),
    ]


def test_status_colors_match_compact_source_labels() -> None:
    assert _category_color("InProgress", "status") == theme.value("status-progress")
    assert _category_color("NeedsReview", "status") == "#f9e4a0"


def test_in_progress_status_palette_is_distinct_and_wcag_accessible() -> None:
    def luminance(color: str) -> float:
        rgb = theme._hex_to_rgb(color)
        return sum(
            weight * (channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4)
            for weight, channel in zip((0.2126, 0.7152, 0.0722), rgb)
        )

    def contrast(first: str, second: str) -> float:
        low, high = sorted((luminance(first), luminance(second)))
        return (high + 0.05) / (low + 0.05)

    progress_bar = theme.value("status-bar-progress")
    assert progress_bar != theme.value("role-transcript")
    assert contrast(progress_bar, "#ffffff") >= 3.0
    assert contrast(progress_bar, theme.value("status-bar-other")) >= 3.0

    for kind in ("progress", "review", "completed", "unknown"):
        bg = theme.value(f"status-{kind}-background")
        fg = theme.value(f"status-{kind}-text")
        assert contrast(fg, bg) >= 4.5, f"status-{kind} text/background contrast too low"


def test_status_chart_is_a_largest_first_direct_labeled_bar() -> None:
    figure = _bar_chart(
        pd.DataFrame(
            {
                "status": ["Completed", "Needs Review", "In Progress"],
                "count": [30, 8, 12],
            }
        ),
        "status",
        "count",
        "Cases by Status",
        "Records",
        color_dimension="status",
        largest_first=True,
    )

    trace = figure.data[0]
    assert trace.type == "bar"
    assert trace.orientation == "h"
    assert list(trace.y) == ["Completed", "In Progress", "Needs Review"]
    assert list(trace.text) == [30, 12, 8]
    assert trace.textposition == "outside"
    assert list(trace.marker.color) == [
        _category_color("Completed", "status"),
        _category_color("In Progress", "status"),
        _category_color("Needs Review", "status"),
    ]
    assert figure.layout.yaxis.autorange == "reversed"
