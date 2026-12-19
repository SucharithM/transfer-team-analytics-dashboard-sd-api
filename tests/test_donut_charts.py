import pandas as pd
import pytest

from workflow_dashboard import theme
from workflow_dashboard.charts.common import (
    workflow_step_role_color as _workflow_step_role_color,
)
from workflow_dashboard.charts.workload import workload_bar_chart as _workload_bar_chart
from workflow_dashboard.dashboard_components import (
    status_mix_visual as _status_mix_visual,
)


def test_workload_bar_chart_orders_and_displays_counts_and_shares() -> None:
    table = pd.DataFrame(
        {
            "category": ["Beta", "Gamma", "Alpha"],
            "count": [2, 6, 2],
        }
    )

    figure = _workload_bar_chart(
        table,
        "category",
        "count",
        "Open cases",
        value_label="Open cases",
        color_dimension="staff_uniform",
    )

    trace = figure.data[0]
    assert trace.type == "bar"
    assert trace.orientation == "h"
    assert list(trace.y) == ["Gamma", "Alpha", "Beta"]
    assert list(trace.x) == [6, 2, 2]
    assert list(trace.text) == ["6 · 60.0%", "2 · 20.0%", "2 · 20.0%"]
    assert [list(point) for point in trace.customdata] == [
        ["Gamma", "60.0%"],
        ["Alpha", "20.0%"],
        ["Beta", "20.0%"],
    ]
    assert list(trace.marker.color) == list(
        theme.generate_shades(theme.value("workload-staff"), 3)
    )
    assert trace.marker.line.width == 0
    assert figure.layout.bargap == pytest.approx(theme.number("chart-workload-bar-gap"))
    assert "Open cases: %{x:,}" in trace.hovertemplate
    assert "Share: %{customdata[1]}" in trace.hovertemplate
    assert figure.layout.yaxis.autorange == "reversed"
    assert figure.layout.showlegend is False


def test_workload_bar_chart_keeps_empty_state() -> None:
    figure = _workload_bar_chart(
        pd.DataFrame(columns=["category", "count"]),
        "category",
        "count",
        "Open cases",
    )

    assert len(figure.data) == 0
    assert figure.layout.annotations[0].text == "No data available"
    assert figure.layout.height == theme.number("chart-height-empty")


def test_status_mix_visual_renders_inline_kpis_svg_bar_and_escapes_labels() -> None:
    table = pd.DataFrame(
        {
            "status": ["Completed", "Needs Review", "In Progress", "Other <custom>"],
            "count": [662, 77, 61, 1],
        }
    )

    markup = _status_mix_visual(table)

    assert 'id="plot-status-mix"' in markup
    assert 'class="status-kpi-grid"' in markup
    assert 'class="status-bar-svg"' in markup
    assert markup.count('class="status-kpi"') == 4
    assert markup.count('class="status-bar-segment"') == 4
    assert 'data-status-color="status-bar-completed"' in markup
    assert 'data-status-color="status-bar-review"' in markup
    assert 'data-status-color="status-bar-progress"' in markup
    assert 'data-status-color="status-bar-other"' in markup
    assert "662" in markup and "82.6%" in markup
    assert "Other &lt;custom&gt;" in markup
    assert "Other <custom>" not in markup
    assert "style=" not in markup


def test_status_mix_visual_handles_empty_and_zero_tables() -> None:
    empty_markup = _status_mix_visual(pd.DataFrame(columns=["status", "count"]))
    zero_markup = _status_mix_visual(pd.DataFrame({"status": ["Completed"], "count": [0]}))
    assert "No data available" in empty_markup
    assert "No data available" in zero_markup
    assert 'id="plot-status-mix"' in empty_markup
    assert 'id="plot-status-mix"' in zero_markup


def test_workflow_step_role_colors_group_transcript_faculty_and_other() -> None:
    assert _workflow_step_role_color("Transcript Evaluator") == theme.value("role-transcript")
    assert _workflow_step_role_color(
        "Transcript Evaluator - Pending Student Syllabi"
    ) == theme.value("role-transcript")
    assert _workflow_step_role_color(
        "Faculty Evaluator - Initial Review"
    ) == theme.value("role-faculty")
    assert _workflow_step_role_color(
        "Faculty Evaluator - Second Review"
    ) == theme.value("role-faculty")
    assert _workflow_step_role_color("Unknown Queue") == theme.value("role-other")
    assert _workflow_step_role_color("No step") == theme.value("role-other")
