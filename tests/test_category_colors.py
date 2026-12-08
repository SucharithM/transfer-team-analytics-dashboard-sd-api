import pandas as pd

from workflow_dashboard import theme
from workflow_dashboard.dashboard_content import WORKFLOW_STEP_ORDER

from workflow_dashboard.dashboard_html import (
    _aging_by_step_chart,
    _bar_chart,
    _category_color,
    _donut_chart,
    _submitted_by_date_heatmap,
)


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

    donut = _donut_chart(
        table,
        "owner",
        "count",
        "Open cases",
        color_dimension="staff",
        category_order=roster,
    )
    bar = _bar_chart(
        table,
        "owner",
        "count",
        "Submission volume",
        "Records",
        color_dimension="staff",
        category_order=roster,
    )
    donut_colors = dict(
        zip(donut.data[0].labels, donut.data[0].marker.colors)
    )
    bar_colors = dict(zip(bar.data[0].y, bar.data[0].marker.color))
    expected_colors = dict(zip(roster, (
        "#aed6f1", "#a9dfbf", "#c9b8e8", "#fac9a6",
        "#f9e4a0", "#f4b8c1", "#b8cce0", "#b2e4d8",
    )))
    assert donut_colors == bar_colors == expected_colors


def test_workflow_step_colors_match_across_overview_donut_and_aging_bars() -> None:
    table = pd.DataFrame({
        "step_name": WORKFLOW_STEP_ORDER,
        "count": [2, 6, 3, 1, 5, 4],
        "age_days": [7, 3, 2, 9, 1, 5],
    })
    donut = _donut_chart(table, "step_name", "count", "Open cases", color_dimension="workflow_step")
    overview = _bar_chart(
        table, "step_name", "count", "Open cases", "Cases",
        color_dimension="workflow_step", largest_first=True,
    )
    aging = _aging_by_step_chart(table)

    donut_colors = dict(zip(donut.data[0].labels, donut.data[0].marker.colors))
    overview_colors = dict(zip(
        (label.replace("<br>", " ") for label in overview.data[0].y),
        overview.data[0].marker.color,
    ))
    aging_colors = dict(zip(aging.data[0].y, aging.data[0].marker.color))
    assert donut_colors == overview_colors == aging_colors
    assert all(
        chart.data[0].marker.line.color == "#00396e"
        for chart in (donut, overview, aging)
    )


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
    assert colorscale == [theme.value("primary-soft"), theme.value("primary")]


def test_status_colors_match_compact_source_labels() -> None:
    assert _category_color("InProgress", "status") == theme.value("status-progress")
    assert _category_color("NeedsReview", "status") == "#f9e4a0"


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
