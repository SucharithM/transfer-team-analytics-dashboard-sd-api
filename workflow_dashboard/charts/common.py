"""Shared chart appearance, colors, label wrapping, and base Plotly layouts."""

from __future__ import annotations

import hashlib
import math
import textwrap

import pandas as pd
import plotly.graph_objects as go

from .. import dashboard_content as content
from .. import theme
from ..time_utils import dashboard_timestamp

PRIMARY = theme.value("primary")
PRIMARY_DARK = theme.value("primary-dark")
TEXT = theme.value("text")
MUTED = theme.value("muted")
SURFACE_MUTED = theme.value("surface-muted")
FONT_FAMILY = theme.value("font-family")
CATEGORY_TOKENS = tuple(f"category-{index}" for index in range(1, 9))
CATEGORY_COLORWAY = tuple(theme.value(token) for token in CATEGORY_TOKENS)
STATUS_COLORS = {
    "completed": theme.value("status-completed"),
    "needs review": theme.value("status-review"),
    "in progress": theme.value("status-progress"),
    "no status": theme.value("status-missing"),
}
STAFF_COLORS = {
    content.MISSING_SUBMITTER.casefold(): theme.value("staff-missing"),
}
AGING_RISK_COLORS = tuple(theme.value(f"risk-{index}") for index in range(1, 7))


def is_missing_submitter_label(value: object) -> bool:
    """Identify only the exact unattributed missing-submitter display label."""
    if value is None or pd.isna(value):
        return False
    return str(value) == content.MISSING_SUBMITTER


def category_key(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    return " ".join(str(value).split()).casefold()


def stable_fallback_color(value: object) -> str:
    digest = hashlib.sha256(category_key(value).encode("utf-8")).digest()
    # Use different bytes from category_index so matching fills can have different patterns.
    return CATEGORY_COLORWAY[int.from_bytes(digest[-4:], "big") % len(CATEGORY_COLORWAY)]


def workflow_step_role(value: object) -> str:
    """Group workflow steps into Transfer Credit vs. Faculty ownership."""
    key = category_key(value)
    if key.startswith("transcript evaluator"):
        return "transcript"
    if key.startswith("faculty evaluator"):
        return "faculty"
    return "other"


def workflow_step_role_color(value: object) -> str:
    return theme.value(f"role-{workflow_step_role(value)}")


def _status_label(value: object) -> str:
    if value is None or pd.isna(value) or not str(value).strip():
        return "No status"
    return content.status_display_label(str(value).strip())


def status_bar_token(value: object) -> str:
    key = category_key(_status_label(value))
    if key == "completed":
        return "status-bar-completed"
    if key == "needs review":
        return "status-bar-review"
    if key == "in progress":
        return "status-bar-progress"
    if key == "no status":
        return "status-bar-missing"
    return "status-bar-other"


def category_color(
    value: object,
    dimension: str,
    *,
    category_order: tuple[str, ...] = (),
) -> str:
    """Resolve one stable color from semantic dimension and category label."""
    key = category_key(value)
    if dimension == "status":
        key = category_key(_status_label(value))
        if key.startswith("other (") and key.endswith(" statuses)"):
            return theme.value("status-other")
        return STATUS_COLORS.get(key, stable_fallback_color(value))
    if dimension == "workflow_role":
        return workflow_step_role_color(value)
    if dimension == "workflow_step":
        step_colors = {
            category_key(step): CATEGORY_COLORWAY[index % len(CATEGORY_COLORWAY)]
            for index, step in enumerate(content.WORKFLOW_STEP_ORDER)
        }
        return step_colors.get(key, stable_fallback_color(value))
    if dimension == "staff_uniform":
        if is_missing_submitter_label(value):
            return theme.value("workload-staff-missing")
        return theme.value("workload-staff")
    if dimension == "staff":
        if is_missing_submitter_label(value):
            return theme.value("staff-missing")
        staff_colors = {
            category_key(member): CATEGORY_COLORWAY[index % len(CATEGORY_COLORWAY)]
            for index, member in enumerate(category_order)
        }
        return staff_colors.get(key, stable_fallback_color(value))
    return stable_fallback_color(value)


def category_index(value: object) -> int:
    key = category_key(value)
    known = [category_key(step) for step in content.WORKFLOW_STEP_ORDER]
    return known.index(key) if key in known else int.from_bytes(
        hashlib.sha256(key.encode()).digest()[:4], "big"
    )


def shaded_role_colors(
    values: list[object],
    *,
    active_mask: list[bool] | None = None,
) -> list[str]:
    """Assign rank-ordered generated shades within each workflow ownership role."""
    roles = [workflow_step_role(value) for value in values]
    mask = active_mask if active_mask is not None else [True] * len(values)
    counts: dict[str, int] = {}
    for role, active in zip(roles, mask):
        if active:
            counts[role] = counts.get(role, 0) + 1
    ramps = {
        role: iter(theme.generate_shades(theme.value(f"role-{role}"), count))
        for role, count in counts.items()
    }
    return [
        next(ramps[role]) if active else theme.value(f"role-{role}")
        for role, active in zip(roles, mask)
    ]


def shaded_staff_colors(values: list[object]) -> list[str]:
    """Assign rank-ordered generated shades to named staff; keep missing neutral."""
    is_missing = [is_missing_submitter_label(value) for value in values]
    named_count = sum(not missing for missing in is_missing)
    ramp = iter(theme.generate_shades(theme.value("workload-staff"), named_count))
    missing_color = theme.value("workload-staff-missing")
    return [missing_color if missing else next(ramp) for missing in is_missing]


def category_colors(
    values: list[object],
    dimension: str,
    *,
    category_order: tuple[str, ...] = (),
    active_mask: list[bool] | None = None,
) -> list[str]:
    if dimension == "workflow_role":
        return shaded_role_colors(values, active_mask=active_mask)
    if dimension == "staff_uniform":
        return shaded_staff_colors(values)
    return [
        category_color(
            value,
            dimension,
            category_order=category_order,
        )
        for value in values
    ]


def format_generated_at(generated_at: pd.Timestamp) -> str:
    local = dashboard_timestamp(generated_at)
    time_text = local.strftime("%I:%M %p").lstrip("0")
    return f"{local.strftime('%Y-%m-%d')} at {time_text} {local.strftime('%Z')}"


def format_month_day(value: pd.Timestamp) -> str:
    """Format abbreviated month and day without POSIX-only strftime flags."""
    return f"{value.strftime('%b')} {value.day}"


def wrap_label(value: object, width: int = 26) -> str:
    text = (
        content.COMMON.missing_value
        if value is None or pd.isna(value) or str(value).strip() == ""
        else str(value)
    )
    return "<br>".join(textwrap.wrap(text, width=width)) or text


def empty_figure(title: str, *, message: str | None = None) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        title=dict(text=""),
        font=dict(family=FONT_FAMILY, size=theme.number("chart-font-size"), color=TEXT),
        annotations=[
            dict(
                text=message or content.COMMON.empty_figure,
                x=0.5,
                y=0.5,
                xref="paper",
                yref="paper",
                showarrow=False,
                font=dict(color=MUTED),
            )
        ],
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        height=theme.number("chart-height-empty"),
        margin=theme.margin("chart-margin-empty"),
        paper_bgcolor=theme.value("chart-paper"),
        plot_bgcolor=SURFACE_MUTED,
    )
    return fig


def base_layout(
    fig: go.Figure,
    title: str,
    *,
    height: float = theme.number("chart-height-base"),
) -> go.Figure:
    fig.update_layout(
        title=dict(text=""),
        font=dict(
            family=FONT_FAMILY,
            color=TEXT,
            size=theme.number("chart-font-size"),
        ),
        paper_bgcolor=theme.value("chart-paper"),
        plot_bgcolor=SURFACE_MUTED,
        margin=theme.margin("chart-margin-base"),
        height=math.ceil(height * theme.number("chart-height-scale")),
        hoverlabel=dict(
            bgcolor=TEXT,
            bordercolor=TEXT,
            font=dict(
                family=FONT_FAMILY,
                color=theme.value("on-accent"),
                size=theme.number("chart-label-size"),
            ),
        ),
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.2,
            xanchor="left",
            x=0,
            font=dict(size=theme.number("chart-label-size"), color=MUTED),
        ),
        colorway=CATEGORY_COLORWAY,
    )
    fig.update_xaxes(
        gridcolor=theme.value("chart-grid"),
        linecolor=theme.value("chart-grid"),
        tickcolor=theme.value("chart-grid"),
        zeroline=False,
        title_font=dict(size=theme.number("chart-label-size")),
        tickfont=dict(color=MUTED),
    )
    fig.update_yaxes(
        gridcolor=theme.value("chart-grid"),
        linecolor=theme.value("chart-grid"),
        tickcolor=theme.value("chart-grid"),
        zeroline=False,
        title_font=dict(size=theme.number("chart-label-size")),
        tickfont=dict(color=MUTED),
    )
    return fig


def line_marker_sizes(values: object) -> float | list[float]:
    """Show uniform markers on sparse series; keep only isolated points on dense runs."""
    items = list(values) if values is not None else []
    valid = [not pd.isna(value) for value in items]
    point_size = theme.number("chart-line-point-size")
    if sum(valid) <= 35:
        return point_size
    sizes: list[float] = []
    count = len(valid)
    for index, is_valid in enumerate(valid):
        if not is_valid:
            sizes.append(0.0)
            continue
        left_valid = index > 0 and valid[index - 1]
        right_valid = index + 1 < count and valid[index + 1]
        sizes.append(0.0 if (left_valid or right_valid) else point_size)
    return sizes


def has_internal_gaps(values: object) -> bool:
    """Detect missing values between the first and last valid points."""
    items = list(values) if values is not None else []
    valid_indices = [index for index, value in enumerate(items) if not pd.isna(value)]
    if len(valid_indices) < 2:
        return False
    return (valid_indices[-1] - valid_indices[0] + 1) > len(valid_indices)
