"""Plotly HTML conversion with explicit figure ordering, readiness, and CSP collection."""

from __future__ import annotations

from collections.abc import Mapping
import plotly.graph_objects as go
from plotly.io import to_html

from ..dashboard_assets import ScriptRegistry

# Explicit figure conversion order independent of dictionary construction order.
# The first figure embeds the single standalone Plotly runtime library.
FIGURE_ORDER: tuple[str, ...] = (
    "overview_steps",
    "overview_completions",
    "in_the_works_by_step",
    "aging_by_step",
    "workflow_aging_matrix",
    "age_idle_action_matrix",
    "owner_workload",
    "submitted_by_workload",
    "submitted_by_date_activity",
    "backlog_trend",
    "daily_closures",
    "closed_by_month",
    "age_trend",
    "recent_closures",
)

SCROLLABLE_FIGURE_KEYS: frozenset[str] = frozenset(
    {
        "closed_by_month",
        "daily_closures",
        "recent_closures",
        "backlog_trend",
        "age_trend",
        "overview_steps",
        "overview_completions",
        "in_the_works_by_step",
        "owner_workload",
        "submitted_by_workload",
        "submitted_by_date_activity",
        "aging_by_step",
        "workflow_aging_matrix",
    }
)

MOBILE_FIT_FIGURE_KEYS: frozenset[str] = frozenset(
    {
        "overview_completions",
        "recent_closures",
        "daily_closures",
        "closed_by_month",
        "backlog_trend",
        "age_trend",
    }
)

PLOTLY_CONFIG: dict[str, object] = {
    "responsive": True,
    "displaylogo": False,
    "displayModeBar": "hover",
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "sendChartToCloud"],
}

PLOT_READY_POST_SCRIPT = (
    "(function(gd){"
    "var target=gd&&gd.nodeType===1?gd:document.getElementById('{plot_id}');"
    "if(!target||!target.isConnected||document.getElementById('{plot_id}')!==target"
    "||!target.classList.contains('js-plotly-plot'))return;"
    "target.dataset.chartInitialized='true';"
    "target.dataset.pdfReady='true';"
    "document.dispatchEvent(new CustomEvent('dashboard-chart-ready',{detail:'{plot_id}'}));"
    "})(arguments[0]);"
)


def plot_div_id(key: str) -> str:
    return f"plot-{key.replace('_', '-')}"


def embed_figure(
    key: str,
    fig: go.Figure,
    *,
    include_plotlyjs: bool | str = False,
    scripts: ScriptRegistry | None = None,
) -> str:
    """Convert one Plotly figure to standalone HTML and collect its inline script."""
    plot_html = to_html(
        fig,
        include_plotlyjs=include_plotlyjs,
        full_html=False,
        div_id=plot_div_id(key),
        post_script=PLOT_READY_POST_SCRIPT,
        config=dict(PLOTLY_CONFIG),
    )
    if scripts is not None:
        scripts.register_fragment(plot_html)
    if key in SCROLLABLE_FIGURE_KEYS:
        classes = (
            "scrollable-chart scrollable-chart-fit"
            if key in MOBILE_FIT_FIGURE_KEYS
            else "scrollable-chart"
        )
        return (
            f'<div class="{classes}" tabindex="0" role="region" '
            'aria-label="Chart; scroll horizontally on narrow screens">'
            + plot_html
            + "</div>"
        )
    return plot_html


def validate_figure_inventory(
    figures: Mapping[str, go.Figure],
    *,
    expected_order: tuple[str, ...] = FIGURE_ORDER,
) -> tuple[str, ...]:
    """Validate required, unexpected, repeated inventory entries and derived div IDs."""
    seen_order: set[str] = set()
    repeated_order: list[str] = []
    for key in expected_order:
        if key in seen_order:
            repeated_order.append(key)
        seen_order.add(key)
    if repeated_order:
        raise ValueError(
            f"Repeated figure inventory entries: {', '.join(sorted(set(repeated_order)))}"
        )

    derived_ids: dict[str, str] = {}
    duplicate_ids: list[str] = []
    for key in expected_order:
        div_id = plot_div_id(key)
        if div_id in derived_ids:
            duplicate_ids.append(f"{div_id} ({derived_ids[div_id]}, {key})")
        else:
            derived_ids[div_id] = key
    if duplicate_ids:
        raise ValueError(
            f"Duplicate derived plot div IDs: {', '.join(duplicate_ids)}"
        )

    missing = [key for key in expected_order if key not in figures]
    if missing:
        raise ValueError(f"Missing required figure keys: {', '.join(missing)}")

    unexpected = [key for key in figures if key not in seen_order]
    if unexpected:
        raise ValueError(
            f"Unexpected figure keys outside inventory: {', '.join(sorted(unexpected))}"
        )

    return tuple(expected_order)


def embed_figures(
    figures: Mapping[str, go.Figure],
    *,
    scripts: ScriptRegistry | None = None,
    expected_order: tuple[str, ...] = FIGURE_ORDER,
) -> dict[str, str]:
    """Validate and convert all report figures in canonical order with one Plotly runtime."""
    ordered_keys = validate_figure_inventory(figures, expected_order=expected_order)
    divs: dict[str, str] = {}
    for index, key in enumerate(ordered_keys):
        divs[key] = embed_figure(
            key,
            figures[key],
            include_plotlyjs=(index == 0),
            scripts=scripts,
        )
    return divs
