"""Standalone HTML dashboard rendering with embedded Plotly."""

from __future__ import annotations

import base64
import hashlib
import html
import json
import math
import re
import textwrap
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.io import to_html

from . import dashboard_content as content
from .dashboard_navigation import NAVIGATION_SCRIPT, tab_bar
from .dashboard_tooltips import TOOLTIP_SCRIPT
from .dashboard_print import export_script
from .dashboard_data import DATA_SCRIPT, chart_data
from .dashboard_responsive import RESPONSIVE_SCRIPT
from .dashboard_observations import (
    OBSERVATION_SCRIPT,
    format_reason_label,
    observation_controls,
    observation_reason_kind,
    observation_value,
)
from .analytics import (
    AGING_BAND_LABELS,
    AnalyticsBundle,
    _evaluation_type,
    canonical_submitter,
    submitter_display_map,
)
from .number_format import format_one_decimal
from . import theme
from .time_utils import dashboard_time_series, dashboard_timestamp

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


def _category_key(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    return " ".join(str(value).split()).casefold()


def _stable_fallback_color(value: object) -> str:
    digest = hashlib.sha256(_category_key(value).encode("utf-8")).digest()
    # Use different bytes from _category_index so matching fills can have different patterns.
    return CATEGORY_COLORWAY[int.from_bytes(digest[-4:], "big") % len(CATEGORY_COLORWAY)]


def _workflow_step_role(value: object) -> str:
    """Group workflow steps into Transfer Credit vs. Faculty ownership."""
    key = _category_key(value)
    if key.startswith("transcript evaluator"):
        return "transcript"
    if key.startswith("faculty evaluator"):
        return "faculty"
    return "other"


def _workflow_step_role_color(value: object) -> str:
    return theme.value(f"role-{_workflow_step_role(value)}")


def _status_bar_token(value: object) -> str:
    key = _category_key(observation_value("status", value))
    if key == "completed":
        return "status-bar-completed"
    if key == "needs review":
        return "status-bar-review"
    if key == "in progress":
        return "status-bar-progress"
    if key == "no status":
        return "status-bar-missing"
    return "status-bar-other"


def _role_legend_html(labels: list[object]) -> str:
    """Render a quiet ownership key above role-colored workflow step charts."""
    if not labels:
        return ""
    roles = {_workflow_step_role(label) for label in labels}
    items = [
        ("transcript", "Transcript Evaluator"),
        ("faculty", "Faculty Evaluator"),
    ]
    if "other" in roles:
        items.append(("other", "Other step"))
    entries = "".join(
        f'<li><span class="role-dot" data-role="{role}" aria-hidden="true"></span>'
        f"{html.escape(label)}</li>"
        for role, label in items
    )
    return f'<ul class="role-legend" aria-label="Workflow step ownership">{entries}</ul>'


def _count_pill_text(count: int, singular: str, plural: str) -> str:
    return f"{count:,} {singular if count == 1 else plural}"


def _aging_count_pill(table: pd.DataFrame) -> str:
    if table.empty or not {"age_valid_count", "age_total_count"}.issubset(table.columns):
        return _count_pill_text(0, "open case", "open cases")
    valid = int(pd.to_numeric(table["age_valid_count"], errors="coerce").fillna(0).sum())
    total = int(pd.to_numeric(table["age_total_count"], errors="coerce").fillna(0).sum())
    if valid == total:
        return _count_pill_text(total, "open case", "open cases")
    return f"{valid:,} of {total:,} open cases"


def _matrix_count_pill(table: pd.DataFrame) -> str:
    if table.empty or not {"step_order", "step_total", "excluded_age_count"}.issubset(table.columns):
        return _count_pill_text(0, "open case", "open cases")
    steps = table[["step_order", "step_total", "excluded_age_count"]].drop_duplicates(subset=["step_order"])
    total = int(pd.to_numeric(steps["step_total"], errors="coerce").fillna(0).sum())
    excluded = int(pd.to_numeric(steps["excluded_age_count"], errors="coerce").fillna(0).sum())
    valid = max(0, total - excluded)
    if excluded == 0:
        return _count_pill_text(total, "open case", "open cases")
    return f"{valid:,}/{total:,} open cases aged"


def _category_color(
    value: object,
    dimension: str,
    *,
    category_order: tuple[str, ...] = (),
) -> str:
    """Resolve one stable color from semantic dimension and category label."""

    key = _category_key(value)
    if dimension == "status":
        key = _category_key(observation_value("status", value))
        if key.startswith("other (") and key.endswith(" statuses)"):
            return theme.value("status-other")
        return STATUS_COLORS.get(key, _stable_fallback_color(value))
    if dimension == "workflow_role":
        return _workflow_step_role_color(value)
    if dimension == "workflow_step":
        step_colors = {
            _category_key(step): CATEGORY_COLORWAY[index % len(CATEGORY_COLORWAY)]
            for index, step in enumerate(content.WORKFLOW_STEP_ORDER)
        }
        return step_colors.get(key, _stable_fallback_color(value))
    if dimension == "staff_uniform":
        if key in STAFF_COLORS:
            return theme.value("workload-staff-missing")
        return theme.value("workload-staff")
    if dimension == "staff":
        if key in STAFF_COLORS:
            return STAFF_COLORS[key]
        staff_colors = {
            _category_key(member): CATEGORY_COLORWAY[index % len(CATEGORY_COLORWAY)]
            for index, member in enumerate(category_order)
        }
        return staff_colors.get(key, _stable_fallback_color(value))
    return _stable_fallback_color(value)


def _category_index(value: object) -> int:
    key = _category_key(value)
    known = [_category_key(step) for step in content.WORKFLOW_STEP_ORDER]
    return known.index(key) if key in known else int.from_bytes(
        hashlib.sha256(key.encode()).digest()[:4], 'big'
    )


def _shaded_role_colors(
    values: list[object],
    *,
    active_mask: list[bool] | None = None,
) -> list[str]:
    """Assign rank-ordered generated shades within each workflow ownership role."""
    roles = [_workflow_step_role(value) for value in values]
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


def _shaded_staff_colors(values: list[object]) -> list[str]:
    """Assign rank-ordered generated shades to named staff; keep missing neutral."""
    is_missing = [_category_key(value) in STAFF_COLORS for value in values]
    named_count = sum(not missing for missing in is_missing)
    ramp = iter(theme.generate_shades(theme.value("workload-staff"), named_count))
    missing_color = theme.value("workload-staff-missing")
    return [missing_color if missing else next(ramp) for missing in is_missing]


def _category_colors(
    values: list[object],
    dimension: str,
    *,
    category_order: tuple[str, ...] = (),
    active_mask: list[bool] | None = None,
) -> list[str]:
    if dimension == "workflow_role":
        return _shaded_role_colors(values, active_mask=active_mask)
    if dimension == "staff_uniform":
        return _shaded_staff_colors(values)
    return [
        _category_color(
            value,
            dimension,
            category_order=category_order,
        )
        for value in values
    ]


def _format_generated_at(generated_at: pd.Timestamp) -> str:
    local = dashboard_timestamp(generated_at)
    time_text = local.strftime("%I:%M %p").lstrip("0")
    return f"{local.strftime('%Y-%m-%d')} at {time_text} {local.strftime('%Z')}"


def _format_month_day(value: pd.Timestamp) -> str:
    """Format abbreviated month and day without POSIX-only strftime flags."""
    return f"{value.strftime('%b')} {value.day}"


def _completion_note_text(presentation: content.PresentationContext) -> str:
    """Append undated-completion count once without repeating warning banners."""
    undated = int(presentation.undated_completed_count)
    if undated <= 0:
        return content.COMPLETION_DATE_NOTE
    verb = "case has" if undated == 1 else "cases have"
    return (
        f"{content.COMPLETION_DATE_NOTE} · "
        f"{undated:,} completed {verb} no usable date"
    )


def _status_filter_scope_text(presentation: content.PresentationContext) -> str:
    """Render quiet status-filter scope text for Evaluation Types and print."""
    if not presentation.status_filters:
        return ""
    labels = [
        content.status_display_label(status)
        for status in presentation.status_filters
        if str(status).strip()
    ]
    if not labels:
        return ""
    return f"Included statuses: {', '.join(labels)}"


def _wrap_label(value: object, width: int = 26) -> str:
    text = (
        content.COMMON.missing_value
        if value is None or pd.isna(value) or str(value).strip() == ""
        else str(value)
    )
    return "<br>".join(textwrap.wrap(text, width=width)) or text


def _empty_figure(title: str, *, message: str | None = None) -> go.Figure:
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


def _base_layout(fig: go.Figure, title: str, *, height: float = theme.number("chart-height-base")) -> go.Figure:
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
            bgcolor=TEXT, bordercolor=TEXT,
            font=dict(family=FONT_FAMILY, color=theme.value("on-accent"), size=theme.number("chart-label-size")),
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


def _bar_chart(
    table: pd.DataFrame,
    label_col: str,
    value_col: str,
    title: str,
    x_title: str,
    *,
    one_decimal: bool = False,
    dynamic_height: bool = False,
    color_dimension: str = "generic",
    category_order: tuple[str, ...] = (),
    largest_first: bool = False,
) -> go.Figure:
    if table.empty:
        return _empty_figure(title)
    ordered = table.copy()
    if largest_first:
        ordered["_sort_label"] = ordered[label_col].astype(str).str.casefold()
        ordered = (
            ordered.sort_values(
                [value_col, "_sort_label"],
                ascending=[False, True],
                kind="stable",
            )
            .drop(columns="_sort_label")
            .reset_index(drop=True)
        )
    display_values = (
        [format_one_decimal(value) for value in ordered[value_col]]
        if one_decimal
        else ordered[value_col]
    )
    hovertemplate = "%{y}<br>" + x_title + ": %{x}<extra></extra>"
    customdata = None
    if one_decimal:
        customdata = display_values
        hovertemplate = "%{y}<br>" + x_title + ": %{customdata}<extra></extra>"
    fig = go.Figure(
        go.Bar(
            x=ordered[value_col],
            y=[_wrap_label(value) for value in ordered[label_col]],
            orientation="h",
            marker=dict(
                color=_category_colors(
                    ordered[label_col].tolist(),
                    color_dimension,
                    category_order=category_order,
                ),
                line=dict(
                    color=theme.value("chart-bar-border"),
                    width=0 if color_dimension in {"workflow_role", "staff_uniform"} else theme.number("chart-bar-border-width"),
                ),
                cornerradius=4,
            ),
            text=display_values,
            textposition="outside",
            textfont=dict(color=TEXT, size=theme.number("chart-label-size")),
            cliponaxis=False,
            customdata=customdata,
            hovertemplate=hovertemplate,
        )
    )
    height = theme.number("chart-height-base")
    if dynamic_height:
        height = max(height, theme.number("chart-bar-height-base") + theme.number("chart-bar-row-height") * len(ordered))
    _base_layout(fig, title, height=height)
    fig.update_layout(
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
        bargap=(
            theme.number("chart-workload-bar-gap")
            if color_dimension in {"workflow_role", "staff_uniform"}
            else None
        ),
    )
    fig.update_xaxes(
        title=x_title,
        rangemode="tozero",
        automargin=True,
        showgrid=True,
        showline=False,
        ticks="",
    )
    fig.update_yaxes(
        title="",
        automargin=True,
        autorange="reversed" if largest_first else True,
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    return fig


def _workload_bar_chart(
    table: pd.DataFrame,
    label_col: str,
    value_col: str,
    title: str,
    *,
    value_label: str = content.CHART_LABELS.records,
    color_dimension: str = "generic",
    category_order: tuple[str, ...] = (),
) -> go.Figure:
    """Direct-labeled horizontal bar chart showing counts and shares."""
    if table.empty:
        return _empty_figure(title)

    ordered = table.copy()
    ordered["_sort_label"] = ordered[label_col].astype(str).str.casefold()
    if color_dimension in ("staff", "staff_uniform"):
        ordered["_is_missing"] = ordered[label_col].astype(str).eq(
            content.MISSING_SUBMITTER
        )
        ordered = (
            ordered.sort_values(
                ["_is_missing", value_col, "_sort_label"],
                ascending=[True, False, True],
                kind="stable",
            )
            .drop(columns=["_is_missing", "_sort_label"])
            .reset_index(drop=True)
        )
    else:
        ordered = (
            ordered.sort_values(
                [value_col, "_sort_label"],
                ascending=[False, True],
                kind="stable",
            )
            .drop(columns="_sort_label")
            .reset_index(drop=True)
        )
    raw_labels = [str(value) for value in ordered[label_col]]
    values = pd.to_numeric(ordered[value_col], errors="coerce").fillna(0)
    total = float(values.sum())
    shares = [f"{(float(value) / total if total else 0):.1%}" for value in values]
    bar_text = [f"{int(value):,} · {share}" for value, share in zip(values, shares)]
    colors = _category_colors(
        raw_labels,
        color_dimension,
        category_order=category_order,
    )
    hovertemplate = (
        "%{customdata[0]}<br>"
        + value_label
        + ": %{x:,}<br>"
        + content.CHART_LABELS.share
        + ": %{customdata[1]}<extra></extra>"
    )
    fig = go.Figure(
        go.Bar(
            x=values,
            y=[_wrap_label(value, 24) for value in raw_labels],
            orientation="h",
            marker=dict(
                color=colors,
                line=dict(width=0),
                cornerradius=4,
            ),
            text=bar_text,
            textposition="outside",
            textfont=dict(color=TEXT, size=theme.number("chart-label-size")),
            cliponaxis=False,
            customdata=list(zip(raw_labels, shares)),
            hovertemplate=hovertemplate,
        )
    )
    height = max(
        theme.number("chart-workload-height-min"),
        theme.number("chart-workload-height-base")
        + theme.number("chart-workload-row-height") * len(ordered),
    )
    max_value = max(1.0, float(values.max())) if len(values) else 1.0
    _base_layout(fig, title, height=height)
    fig.update_layout(
        margin=theme.margin("chart-margin-workload"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
        bargap=theme.number("chart-workload-bar-gap"),
    )
    fig.update_xaxes(
        title=value_label,
        rangemode="tozero",
        range=[0, max_value * 1.34],
        automargin=True,
        showgrid=True,
        showline=False,
        ticks="",
    )
    fig.update_yaxes(
        title="",
        automargin=True,
        autorange="reversed",
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    return fig


def _status_mix_visual(table: pd.DataFrame) -> str:
    """Render inline status KPIs and a native SVG 100% stacked proportion bar."""
    if table.empty or not {"status", "count"}.issubset(table.columns):
        return (
            '<div class="status-mix-visual" id="plot-status-mix">'
            f'<div class="empty-table">{html.escape(content.COMMON.empty_figure)}</div>'
            "</div>"
        )

    ordered = table.copy()
    ordered["_sort_label"] = ordered["status"].astype(str).str.casefold()
    ordered["count"] = pd.to_numeric(ordered["count"], errors="coerce").fillna(0)
    ordered = (
        ordered.sort_values(
            ["count", "_sort_label"],
            ascending=[False, True],
            kind="stable",
        )
        .drop(columns="_sort_label")
        .reset_index(drop=True)
    )
    total = float(ordered["count"].sum())
    if total <= 0:
        return (
            '<div class="status-mix-visual" id="plot-status-mix">'
            f'<div class="empty-table">{html.escape(content.COMMON.empty_figure)}</div>'
            "</div>"
        )

    entries = [
        (
            str(row["status"]),
            int(row["count"]),
            f"{(float(row['count']) / total):.1%}",
            _status_bar_token(row["status"]),
        )
        for _, row in ordered.iterrows()
    ]
    kpi_cards = "".join(
        f'<div class="status-kpi">'
        f'<div class="status-kpi-heading">'
        f'<span class="status-swatch" data-status-color="{token}" aria-hidden="true"></span>'
        f'<span class="status-kpi-label">{html.escape(label)}</span>'
        f"</div>"
        f'<div class="status-kpi-values">'
        f'<strong class="status-kpi-count">{count:,}</strong>'
        f'<span class="status-kpi-share">{share}</span>'
        f"</div></div>"
        for label, count, share, token in entries
    )

    nonzero = [(label, count, share, token) for label, count, share, token in entries if count > 0]
    track_width = 1000.0
    gap = 2.0 if len(nonzero) > 1 else 0.0
    usable = track_width - gap * max(0, len(nonzero) - 1)
    min_segment = 4.0 if len(nonzero) * 4.0 <= usable else 0.0
    raw_widths = [usable * (count / total) for _, count, _, _ in nonzero]
    floored = [max(min_segment, width) for width in raw_widths]
    scale = usable / sum(floored) if floored else 1.0
    widths = [width * scale for width in floored]

    rects: list[str] = []
    cursor = 0.0
    for (label, count, share, token), width in zip(nonzero, widths):
        tooltip = f"{label}: {count:,} ({share})"
        rects.append(
            f'<rect class="status-bar-segment" data-status-color="{token}" '
            f'x="{cursor:.2f}" y="0" width="{width:.2f}" height="14">'
            f"<title>{html.escape(tooltip)}</title></rect>"
        )
        cursor += width + gap

    aria_summary = ", ".join(
        f"{label} {count:,} ({share})" for label, count, share, _ in entries
    )
    return (
        '<div class="status-mix-visual" id="plot-status-mix">'
        f'<div class="status-kpi-grid">{kpi_cards}</div>'
        '<div class="status-bar-track">'
        f'<svg class="status-bar-svg" viewBox="0 0 1000 14" preserveAspectRatio="none" '
        f'role="img" aria-label="{html.escape(f"Cases by status proportion: {aria_summary}", quote=True)}">'
        f'{"".join(rects)}</svg></div></div>'
    )


def _latest_daily_history(history: pd.DataFrame) -> pd.DataFrame:
    """Select the latest saved run from each Eastern calendar day."""

    if history.empty or "generated_at" not in history.columns:
        return history.iloc[0:0].copy()

    snapshots = history.copy()
    snapshots["_source_order"] = range(len(snapshots))
    snapshots["_local_run_time"] = dashboard_time_series(snapshots["generated_at"])
    snapshots = snapshots.dropna(subset=["_local_run_time"])
    if snapshots.empty:
        return snapshots.drop(columns=["_source_order", "_local_run_time"])

    snapshots["_snapshot_date"] = snapshots["_local_run_time"].dt.date
    snapshots["_run_id_sort"] = (
        snapshots["run_id"].fillna("").astype(str)
        if "run_id" in snapshots.columns
        else ""
    )
    latest = (
        snapshots.sort_values(
            [
                "_snapshot_date",
                "_local_run_time",
                "_run_id_sort",
                "_source_order",
            ],
            kind="stable",
        )
        .drop_duplicates(subset=["_snapshot_date"], keep="last")
        .sort_values("_snapshot_date", kind="stable")
    )
    return latest.drop(
        columns=[
            "_source_order",
            "_local_run_time",
            "_snapshot_date",
            "_run_id_sort",
        ]
    ).reset_index(drop=True)


def _line_marker_sizes(values: object) -> float | list[float]:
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


def _has_internal_gaps(values: object) -> bool:
    """Detect missing values between the first and last valid points."""
    items = list(values) if values is not None else []
    valid_indices = [index for index, value in enumerate(items) if not pd.isna(value)]
    if len(valid_indices) < 2:
        return False
    return (valid_indices[-1] - valid_indices[0] + 1) > len(valid_indices)


def _apply_age_reference_line(
    fig: go.Figure,
    threshold: float,
    label: str,
    y_values: object,
) -> None:
    """Draw a quiet backlog-threshold line and ensure y-axis headroom."""
    items = () if y_values is None else y_values
    valid_y = [float(value) for value in items if not pd.isna(value)]
    if not valid_y:
        return
    max_y = max(valid_y + [float(threshold)])
    fig.add_shape(
        type="line",
        x0=0,
        x1=1,
        y0=float(threshold),
        y1=float(threshold),
        xref="paper",
        yref="y",
        layer="above",
        line=dict(
            color=theme.value("action-risk-text"),
            width=1.5,
            dash="dot",
        ),
    )
    fig.add_annotation(
        x=0.99,
        y=float(threshold),
        xref="paper",
        yref="y",
        text=label,
        showarrow=False,
        xanchor="right",
        yanchor="bottom",
        yshift=4,
        bgcolor=theme.value("surface"),
        opacity=0.92,
        borderpad=2,
        font=dict(
            color=theme.value("action-risk-text"),
            size=theme.number("chart-small-label-size"),
        ),
    )
    if max_y > 0:
        fig.update_yaxes(range=[0, max_y * 1.16])


def _line_chart(
    history: pd.DataFrame,
    metric: str,
    title: str,
    y_title: str,
    *,
    one_decimal: bool = False,
    coverage_columns: tuple[str, str] | None = None,
    line_color: str = PRIMARY,
    fill_color: str | None = None,
    reference_line: tuple[float, str] | None = None,
) -> go.Figure:
    if history.empty or metric not in history.columns:
        return _empty_figure(title)
    history = _latest_daily_history(history)
    if history.empty:
        return _empty_figure(title)
    empty_message = None
    if history[metric].isna().all():
        total = history.get(coverage_columns[1], pd.Series(dtype=float)).sum() if coverage_columns else 0
        empty_message = content.COMMON.insufficient_data if total else content.COMMON.empty_figure
    local_run_times = dashboard_time_series(history["generated_at"])
    run_time_labels = local_run_times.dt.strftime("%Y-%m-%d %I:%M %p %Z")
    customdata = run_time_labels
    hovertemplate = "%{customdata}<br>" + y_title + ": %{y}<extra></extra>"
    if one_decimal:
        display_values = [format_one_decimal(value, missing=content.COMMON.insufficient_data) for value in history[metric]]
        customdata = list(zip(run_time_labels, display_values))
        hovertemplate = (
            "%{customdata[0]}<br>" + y_title + ": %{customdata[1]}<extra></extra>"
        )
        if coverage_columns is not None and set(coverage_columns).issubset(
            history.columns
        ):
            valid_col, total_col = coverage_columns
            coverage_labels = [
                content.COMMON.valid_count_template.format(
                    valid=int(valid),
                    total=int(total),
                )
                for valid, total in zip(history[valid_col], history[total_col])
            ]
            customdata = list(zip(run_time_labels, display_values, coverage_labels))
            hovertemplate = (
                "%{customdata[0]}<br>"
                + y_title
                + ": %{customdata[1]}<br>"
                + content.CHART_LABELS.coverage
                + ": %{customdata[2]}<extra></extra>"
            )
    y_series = history[metric]
    use_fill = (
        fill_color is not None
        and not y_series.isna().all()
        and not _has_internal_gaps(y_series)
    )
    scatter_kwargs: dict[str, object] = dict(
        x=local_run_times.dt.tz_localize(None).dt.normalize(),
        y=y_series,
        mode="lines+markers",
        connectgaps=False,
        cliponaxis=False,
        line=dict(color=line_color, width=theme.number("chart-line-width")),
        marker=dict(
            size=_line_marker_sizes(y_series),
            color=line_color,
            line=dict(color=theme.value("surface"), width=1.5),
        ),
        customdata=customdata,
        hovertemplate=hovertemplate,
    )
    if use_fill:
        scatter_kwargs["fill"] = "tozeroy"
        scatter_kwargs["fillcolor"] = fill_color
    fig = go.Figure(go.Scatter(**scatter_kwargs))
    _base_layout(fig, title, height=theme.number("chart-height-line"))
    meta: dict[str, object] = {}
    if empty_message:
        meta["empty_message"] = empty_message
        fig.add_annotation(
            text=empty_message,
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
            font=dict(color=MUTED),
        )
    if fill_color is not None:
        meta["fill_color"] = fill_color
    if reference_line is not None:
        meta["reference_line"] = {
            "value": float(reference_line[0]),
            "label": reference_line[1],
        }
    if meta:
        fig.update_layout(meta=meta)
    fig.update_layout(
        margin=theme.margin("chart-margin-line"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
    )
    fig.update_xaxes(
        title=content.CHART_LABELS.date,
        tickformat="%b %-d\n%Y" if local_run_times.dt.year.nunique() > 1 else "%b %-d",
        dtick=86400000 if (local_run_times.max() - local_run_times.min()).days <= 7 else None,
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    if len(history) == 1:
        day = local_run_times.dt.tz_localize(None).dt.normalize().iloc[0]
        fig.update_xaxes(
            range=[day - pd.Timedelta(days=1), day + pd.Timedelta(days=1)],
            tickvals=[day],
            tickformat="%b %-d",
        )
    fig.update_yaxes(
        title=y_title,
        rangemode="tozero",
        showgrid=True,
        zeroline=True,
        zerolinecolor=theme.value("chart-baseline"),
        showline=False,
    )
    if reference_line is not None and not empty_message:
        _apply_age_reference_line(fig, reference_line[0], reference_line[1], y_series)
    return fig


def _aging_by_step_chart(
    table: pd.DataFrame,
    *,
    overall_age_days: float | None = None,
) -> go.Figure:
    title = content.CHART_CONTENT["aging_by_step"].title
    required_columns = {"step_name", "age_days"}
    if table.empty or not required_columns.issubset(table.columns):
        return _empty_figure(title)

    table = table.dropna(subset=["step_name"]).copy()
    if table.empty:
        return _empty_figure(title)

    table = table.sort_values('age_days', ascending=False, na_position='last', kind='stable')
    labels = table.step_name.astype(str).tolist()
    values = [None if pd.isna(v) else float(v) for v in table.age_days]
    display = [format_one_decimal(v, suffix=' days', missing=content.COMMON.insufficient_data) for v in values]
    coverage = [content.COMMON.valid_count_template.format(valid=int(row.get('age_valid_count', 0)),
                 total=int(row.get('age_total_count', 0))) for _, row in table.iterrows()]
    fig = go.Figure(go.Bar(x=values, y=labels, orientation='h',
        text=display,
        textposition='none',
        marker=dict(
            color=_category_colors(
                labels,
                'workflow_role',
                active_mask=[v is not None for v in values],
            ),
            line=dict(width=0),
            cornerradius=4,
        ),
        customdata=list(zip(display, coverage)),
        hovertemplate='%{y}<br>Median Case-Open Age: %{customdata[0]}<br>%{customdata[1]}<extra></extra>'))
    _base_layout(fig, title, height=max(theme.number('chart-aging-height-min'),
        theme.number('chart-aging-height-base') + theme.number('chart-aging-row-height') * len(table)))
    numeric_values = [v for v in values if v is not None]
    max_x = max(
        numeric_values + ([float(overall_age_days)] if overall_age_days is not None and pd.notna(overall_age_days) else []) + [1.0]
    )
    fig.update_layout(
        margin=theme.margin('chart-margin-aging'),
        plot_bgcolor=theme.value('chart-paper'),
        showlegend=False,
        bargap=theme.number('chart-workload-bar-gap'),
    )
    fig.update_xaxes(
        title=content.CHART_LABELS.days,
        rangemode='tozero',
        range=[0, max_x * 1.08],
        showgrid=True,
        showline=False,
        ticks='',
    )
    fig.update_yaxes(
        autorange='reversed',
        tickmode='array',
        tickvals=labels,
        ticktext=[_wrap_label(label, 28) for label in labels],
        showgrid=False,
        showline=True,
        linecolor=theme.value('chart-baseline'),
        ticks='',
    )
    for label, value, text in zip(labels, values, display):
        fig.add_annotation(
            x=1.02,
            y=label,
            xref='paper',
            yref='y',
            text=text,
            showarrow=False,
            xanchor='left',
            font=dict(
                color=MUTED if value is None else TEXT,
                size=theme.number('chart-label-size'),
            ),
        )
    if overall_age_days is not None and pd.notna(overall_age_days):
        median_x = float(overall_age_days)
        fig.add_shape(
            type='line',
            x0=median_x,
            x1=median_x,
            y0=-0.5,
            y1=len(labels) - 0.5,
            xref='x',
            yref='y',
            layer='above',
            opacity=0.9,
            line=dict(color=theme.value('surface'), width=4),
        )
        fig.add_shape(
            type='line',
            x0=median_x,
            x1=median_x,
            y0=-0.5,
            y1=len(labels) - 0.5,
            xref='x',
            yref='y',
            layer='above',
            line=dict(color=TEXT, width=2, dash='dot'),
        )
        ratio = median_x / (max_x * 1.08)
        anchor = 'left' if ratio <= 0.18 else ('right' if ratio >= 0.82 else 'center')
        median_text = f"Overall median: {format_one_decimal(median_x, suffix=' days')}"
        fig.add_annotation(
            x=median_x,
            y=1.03,
            xref='x',
            yref='paper',
            text=median_text,
            showarrow=False,
            xanchor=anchor,
            yanchor='bottom',
            font=dict(color=TEXT, size=theme.number('chart-font-size')),
        )
    return fig


def _daily_closures_chart(table: pd.DataFrame) -> go.Figure:
    title = content.CHART_CONTENT["daily_closures"].title
    required_columns = {"closed_date", "closed_count", "rolling_7_day_avg"}
    if table.empty or not required_columns.issubset(table.columns):
        return _empty_figure(title)
    table = table.dropna(subset=["closed_date", "closed_count"])
    if table.empty:
        return _empty_figure(title)

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=table["closed_date"],
            y=table["closed_count"],
            name=content.CHART_LABELS.daily_closures,
            marker=dict(
                color=theme.value("trend-daily-bar"),
                line=dict(width=0),
                cornerradius=2,
            ),
            hovertemplate=(
                content.CHART_LABELS.close_date
                + ": %{x|%Y-%m-%d}<br>"
                + content.CHART_LABELS.cases_closed
                + ": %{y:,}<extra></extra>"
            ),
        )
    )
    rolling = table.dropna(subset=["rolling_7_day_avg"])
    rolling_mode = "lines+markers" if len(rolling) <= 14 else "lines"
    fig.add_trace(
        go.Scatter(
            x=rolling["closed_date"],
            y=rolling["rolling_7_day_avg"],
            name=content.CHART_LABELS.seven_day_average,
            mode=rolling_mode,
            cliponaxis=False,
            line=dict(color=PRIMARY, width=theme.number("chart-line-width")),
            marker=dict(
                size=theme.number("chart-completion-point-size"),
                color=PRIMARY,
                line=dict(color=theme.value("surface"), width=1.5),
            ),
            customdata=[
                format_one_decimal(value) for value in rolling["rolling_7_day_avg"]
            ],
            hovertemplate=(
                content.CHART_LABELS.date
                + ": %{x|%Y-%m-%d}<br>"
                + content.CHART_LABELS.seven_day_average
                + ": %{customdata}<extra></extra>"
            ),
        )
    )
    _base_layout(fig, title, height=theme.number("chart-height-trend-hero"))
    fig.update_layout(
        margin=theme.margin("chart-margin-trend-daily"),
        plot_bgcolor=theme.value("chart-paper"),
        bargap=theme.number("chart-bar-gap"),
        showlegend=False,
    )
    fig.update_xaxes(
        title=content.CHART_LABELS.close_date,
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    fig.update_yaxes(
        title=content.CHART_LABELS.cases_closed,
        rangemode="tozero",
        showgrid=True,
        zeroline=True,
        zerolinecolor=theme.value("chart-baseline"),
        showline=False,
    )
    return fig


def _recent_closures_series(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
) -> pd.DataFrame | None:
    """Return the seven most recent completed Eastern days with zero-filled counts."""
    required_columns = {"closed_date", "closed_count"}
    if not required_columns.issubset(table.columns):
        return None
    generated_date = dashboard_timestamp(generated_at).tz_localize(None).normalize()
    completed_dates = pd.date_range(
        end=generated_date - pd.Timedelta(days=1),
        periods=7,
        freq="D",
    )
    recent = pd.DataFrame({"closed_date": completed_dates})
    observed = table[["closed_date", "closed_count"]].copy()
    observed["closed_date"] = pd.to_datetime(
        observed["closed_date"], errors="coerce"
    ).dt.normalize()
    observed["closed_count"] = pd.to_numeric(observed["closed_count"], errors="coerce")
    observed = (
        observed.dropna(subset=["closed_date", "closed_count"])
        .groupby("closed_date", as_index=False)["closed_count"]
        .sum()
    )
    recent = recent.merge(observed, on="closed_date", how="left")
    recent["closed_count"] = recent["closed_count"].fillna(0).astype(int)
    return recent


def _recent_closures_count_pill(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
) -> str:
    recent = _recent_closures_series(table, generated_at)
    total = int(recent["closed_count"].sum()) if recent is not None else 0
    return f"{total:,} completed"


def _recent_closures_chart(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
    *,
    height: float | None = None,
) -> go.Figure:
    """Plot closure counts for the seven most recent completed Eastern days."""

    chart_copy = content.CHART_CONTENT["recent_closures"]
    recent = _recent_closures_series(table, generated_at)
    if recent is None:
        return _empty_figure(chart_copy.title)
    max_count = int(recent["closed_count"].max())

    fig = go.Figure(
        go.Scatter(
            x=recent["closed_date"],
            y=recent["closed_count"],
            name=content.CHART_LABELS.cases_closed,
            mode="lines+markers",
            fill="tozeroy",
            fillcolor=theme.value("chart-area-fill"),
            cliponaxis=False,
            line=dict(color=PRIMARY, width=theme.number("chart-line-width")),
            marker=dict(
                size=theme.number("chart-line-point-size"),
                color=PRIMARY,
                line=dict(color=theme.value("surface"), width=1.5),
            ),
            hovertemplate=(
                content.CHART_LABELS.date
                + ": %{x|%Y-%m-%d}<br>"
                + content.CHART_LABELS.cases_closed
                + ": %{y:,}<extra></extra>"
            ),
        )
    )
    _base_layout(
        fig,
        chart_copy.title,
        height=theme.number("chart-height-daily") if height is None else height,
    )
    fig.update_layout(
        margin=theme.margin("chart-margin-line"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
    )
    fig.update_xaxes(
        title=content.CHART_LABELS.date,
        tickformat="%b %-d",
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    yaxis_kwargs: dict[str, object] = dict(
        title=content.CHART_LABELS.cases_closed,
        rangemode="tozero",
        nticks=8,
        dtick=1 if max_count < 8 else None,
        showgrid=True,
        zeroline=True,
        zerolinecolor=theme.value("chart-baseline"),
        showline=False,
    )
    if max_count > 0:
        yaxis_kwargs["range"] = [0, max_count * 1.14]
    fig.update_yaxes(**yaxis_kwargs)
    return fig


def _closed_by_month_trend(table: pd.DataFrame) -> go.Figure:
    title = content.CHART_CONTENT["closed_by_month"].title
    required_columns = {
        "closed_month",
        "closed_month_label",
        "closed_count",
        "median_completion_days",
        "completion_valid_count",
        "completion_total_count",
    }
    if table.empty or not required_columns.issubset(table.columns):
        return _empty_figure(title)

    table = table.dropna(
        subset=["closed_month", "closed_month_label", "closed_count"]
    ).copy()
    table["closed_month_start"] = pd.to_datetime(
        table["closed_month"], format="%Y-%m", errors="coerce"
    )
    table = table.dropna(subset=["closed_month_start"])
    if table.empty:
        return _empty_figure(title)

    median_days = [
        (format_one_decimal(value, suffix=" days") if pd.notna(value) else content.COMMON.insufficient_data)
        for value in table["median_completion_days"]
    ]
    coverage_labels = [
        content.COMMON.valid_count_template.format(
            valid=int(valid),
            total=int(total),
        )
        for valid, total in zip(
            table["completion_valid_count"],
            table["completion_total_count"],
        )
    ]
    is_mtd = [
        str(label).endswith(content.COMMON.month_to_date_suffix)
        for label in table["closed_month_label"]
    ]
    regular_color = theme.value("trend-monthly-bar")
    mtd_fill = theme.value("trend-monthly-mtd-fill")
    mtd_border = theme.value("trend-monthly-mtd-border")
    bar_colors = [mtd_fill if mtd else regular_color for mtd in is_mtd]
    bar_line_colors = [mtd_border if mtd else regular_color for mtd in is_mtd]
    bar_line_widths = [1.5 if mtd else 0.0 for mtd in is_mtd]
    counts = pd.to_numeric(table["closed_count"], errors="coerce").fillna(0).astype(int)
    max_count = int(counts.max()) if len(counts) else 0
    hovertemplate = (
        content.CHART_LABELS.close_month
        + ": %{x|%b %Y}<br>"
        + content.CHART_LABELS.closed_cases
        + ": %{y:,}<br>"
        + content.CHART_LABELS.median_completion
        + ": %{customdata[0]}<br>"
        + content.CHART_LABELS.completion_coverage
        + ": %{customdata[1]}<extra></extra>"
    )
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=table["closed_month_start"],
            y=counts,
            name=content.CHART_LABELS.closed_cases,
            marker=dict(
                color=bar_colors,
                line=dict(color=bar_line_colors, width=bar_line_widths),
                cornerradius=4,
            ),
            text=[f"{int(value):,}" for value in counts],
            textposition="outside",
            textfont=dict(color=TEXT, size=theme.number("chart-small-label-size")),
            cliponaxis=False,
            customdata=list(zip(median_days, coverage_labels)),
            hovertemplate=hovertemplate,
        )
    )
    _base_layout(fig, title, height=theme.number("chart-height-trend"))
    fig.update_layout(
        margin=theme.margin("chart-margin-trend-monthly"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
    )
    fig.update_xaxes(
        title=content.CHART_LABELS.close_month,
        type="date",
        tickmode="array",
        tickvals=table["closed_month_start"],
        ticktext=[
            date.strftime("%b %y")
            + (content.COMMON.month_to_date_suffix
               if label.endswith(content.COMMON.month_to_date_suffix) else "")
            for date, label in zip(table["closed_month_start"], table["closed_month_label"])
        ],
        automargin=True,
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    yaxis_kwargs: dict[str, object] = dict(
        title=content.CHART_LABELS.closed_cases,
        rangemode="tozero",
        showgrid=True,
        zeroline=True,
        zerolinecolor=theme.value("chart-baseline"),
        showline=False,
    )
    if max_count > 0:
        yaxis_kwargs["range"] = [0, max_count * 1.18]
    fig.update_yaxes(**yaxis_kwargs)
    return fig


def _ordered_submitters(table: pd.DataFrame) -> list[str]:
    """Return submitters sorted by volume descending with Missing Name Data pinned last."""
    if table.empty or not {"owner", "count"}.issubset(table.columns):
        return []
    ordered = table[["owner", "count"]].copy()
    ordered["owner"] = ordered["owner"].astype(str)
    ordered["count"] = pd.to_numeric(ordered["count"], errors="coerce").fillna(0)
    ordered["_is_missing"] = ordered["owner"].eq(content.MISSING_SUBMITTER)
    ordered["_sort_label"] = ordered["owner"].str.casefold()
    ordered = ordered.sort_values(
        ["_is_missing", "count", "_sort_label"],
        ascending=[True, False, True],
        kind="stable",
    )
    return ordered["owner"].tolist()


def _canonical_submitter_map(
    analytics: AnalyticsBundle,
    df: pd.DataFrame,
) -> dict[str, str]:
    """Build the full-population canonical submitter display map."""
    mapping = (
        submitter_display_map(df)
        if not df.empty
        else {"": content.MISSING_SUBMITTER}
    )
    workload = analytics.chart_tables.get("submitted_by_workload")
    if workload is not None and not workload.empty and "owner" in workload.columns:
        for owner in workload["owner"].astype(str):
            if owner == content.MISSING_SUBMITTER:
                continue
            mapping.setdefault(owner.casefold(), owner)
    mapping[""] = content.MISSING_SUBMITTER
    return mapping


def _submitted_by_workload_chart(
    table: pd.DataFrame,
    *,
    open_table: pd.DataFrame | None = None,
    backlog_counts: dict[str, int] | None = None,
) -> go.Figure:
    """Stacked horizontal bar chart: Open anchored left, Completed stacked right."""
    title = content.CHART_CONTENT["submitted_by_workload"].title
    if table.empty or not {"owner", "count"}.issubset(table.columns):
        return _empty_figure(title)

    order = _ordered_submitters(table)
    if not order:
        return _empty_figure(title)

    totals_map = dict(
        zip(
            table["owner"].astype(str),
            pd.to_numeric(table["count"], errors="coerce").fillna(0).astype(int),
        )
    )
    open_map = (
        dict(
            zip(
                open_table["owner"].astype(str),
                pd.to_numeric(open_table["count"], errors="coerce").fillna(0).astype(int),
            )
        )
        if open_table is not None
        and not open_table.empty
        and {"owner", "count"}.issubset(open_table.columns)
        else {}
    )
    backlog_map = backlog_counts or {}

    totals = [int(totals_map.get(owner, 0)) for owner in order]
    open_counts = [min(total, int(open_map.get(owner, 0))) for owner, total in zip(order, totals)]
    completed_counts = [max(0, total - open_count) for total, open_count in zip(totals, open_counts)]
    backlogs = [int(backlog_map.get(owner, 0)) for owner in order]
    grand_total = sum(totals)
    shares = [f"{(total / grand_total if grand_total else 0):.1%}" for total in totals]
    y_labels = [_wrap_label(owner, 24) for owner in order]

    customdata = [
        [owner, f"{total:,}", f"{open_c:,}", f"{comp_c:,}", f"{backlog_c:,}", share]
        for owner, total, open_c, comp_c, backlog_c, share in zip(
            order, totals, open_counts, completed_counts, backlogs, shares
        )
    ]
    hovertemplate = (
        "%{customdata[0]}<br>"
        + "Total cases: %{customdata[1]}<br>"
        + "Open: %{customdata[2]}<br>"
        + "Completed: %{customdata[3]}<br>"
        + "Backlog: %{customdata[4]}<br>"
        + content.CHART_LABELS.share
        + ": %{customdata[5]}<extra></extra>"
    )

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=open_counts,
            y=y_labels,
            name="Open",
            orientation="h",
            marker=dict(
                color=theme.value("workload-staff"),
                line=dict(width=0),
            ),
            customdata=customdata,
            hovertemplate=hovertemplate,
        )
    )
    fig.add_trace(
        go.Bar(
            x=completed_counts,
            y=y_labels,
            name="Completed",
            orientation="h",
            marker=dict(
                color=theme.value("status-bar-completed"),
                line=dict(width=0),
            ),
            customdata=customdata,
            hovertemplate=hovertemplate,
        )
    )

    height = max(
        theme.number("chart-workload-height-min"),
        theme.number("chart-workload-height-base")
        + theme.number("chart-workload-row-height") * len(order),
    )
    max_total = max(1.0, float(max(totals))) if totals else 1.0
    _base_layout(fig, title, height=height)
    fig.update_layout(
        barmode="stack",
        barcornerradius=4,
        margin=theme.margin("chart-margin-staff-volume"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
        bargap=theme.number("chart-workload-bar-gap"),
    )
    fig.update_xaxes(
        title=content.CHART_LABELS.records,
        rangemode="tozero",
        range=[0, max_total * 1.34],
        automargin=True,
        showgrid=True,
        showline=False,
        ticks="",
    )
    fig.update_yaxes(
        title="",
        categoryorder="array",
        categoryarray=y_labels,
        automargin=True,
        autorange="reversed",
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    for y_label, total, share in zip(y_labels, totals, shares):
        fig.add_annotation(
            x=total,
            y=y_label,
            xref="x",
            yref="y",
            text=f"{total:,} · {share}",
            showarrow=False,
            xanchor="left",
            xshift=8,
            font=dict(color=TEXT, size=theme.number("chart-label-size")),
        )

    missing_indices = [
        idx
        for idx, owner in enumerate(order)
        if owner == content.MISSING_SUBMITTER
    ]
    if missing_indices and missing_indices[0] > 0:
        divider_y = missing_indices[0] - 0.5
        fig.add_shape(
            type="line",
            x0=0,
            x1=1,
            y0=divider_y,
            y1=divider_y,
            xref="paper",
            yref="y",
            layer="above",
            line=dict(color=theme.value("border-strong"), width=1, dash="dot"),
        )
    return fig


def _staff_heatmap_colorscale() -> list[list[float | str]]:
    """Return the five-stop monotonic blue scale starting at --matrix-empty."""
    return [
        [0.0, theme.value("matrix-empty")],
        [0.22, theme.value("heatmap-step-1")],
        [0.50, theme.value("heatmap-step-2")],
        [0.78, theme.value("heatmap-step-3")],
        [1.0, theme.value("heatmap-step-4")],
    ]


def _staff_heatmap_scale_html() -> str:
    """Quiet five-step intensity key replacing Plotly's overlapping colorbar."""
    swatches = "".join(
        f'<span class="staff-scale-swatch" data-scale-step="{step}" aria-hidden="true"></span>'
        for step in range(5)
    )
    return (
        '<div class="staff-heatmap-scale" aria-label="Color intensity scale from fewer to more cases">'
        f"<span>Less</span>{swatches}<span>More</span></div>"
    )


def _build_staff_heatmap_figure(
    count_rows: list[list[int]],
    col_labels: list[str],
    col_hover_labels: list[str],
    staff_order: list[str],
    *,
    period_label: str,
    granularity: str,
    x_title: str,
    tick_indices: list[int] | None = None,
) -> go.Figure:
    title = content.CHART_CONTENT["submitted_by_date_activity"].title
    if not staff_order or not col_labels:
        return _empty_figure(title)

    flat_counts = [count for row in count_rows for count in row]
    max_count = max(flat_counts) if flat_counts else 0
    row_totals = [sum(row) for row in count_rows]

    z_rows: list[list[float]] = []
    for row in count_rows:
        z_row: list[float] = []
        for count in row:
            if count <= 0 or max_count <= 0:
                z_row.append(0.0)
            else:
                z_row.append(0.22 + 0.78 * math.sqrt(count / max_count))
        z_rows.append(z_row)

    y_labels = [_wrap_label(owner, 22) for owner in staff_order]
    customdata = [
        [
            [owner, hover_period, int(count), int(row_total)]
            for hover_period, count in zip(col_hover_labels, counts)
        ]
        for owner, counts, row_total in zip(staff_order, count_rows, row_totals)
    ]

    dense = len(col_labels) > 18
    xgap = 1.5 if dense else theme.number("chart-cell-gap")
    ygap = theme.number("chart-cell-gap")
    period_heading = "Month" if granularity == "monthly" else content.CHART_LABELS.date
    heatmap_margin = theme.margin("chart-margin-staff-heatmap")
    chrome_width = heatmap_margin["l"] + heatmap_margin["r"]
    max_chars = len(f"{max_count:,}") if max_count > 0 else 1
    if dense:
        cell_px = max(26, min(46, max_chars * 6 + 8))
        min_width = max(720, chrome_width + len(col_labels) * cell_px)
    else:
        min_width = 720

    fig = go.Figure(
        go.Heatmap(
            z=z_rows,
            x=col_labels,
            y=y_labels,
            customdata=customdata,
            colorscale=_staff_heatmap_colorscale(),
            zmin=0.0,
            zmax=1.0,
            showscale=False,
            xgap=xgap,
            ygap=ygap,
            hoverongaps=False,
            hovertemplate=(
                period_heading
                + ": %{customdata[1]}<br>"
                + content.CHART_LABELS.submitter
                + ": %{customdata[0]}<br>"
                + content.CHART_LABELS.submissions
                + ": %{customdata[2]:,}<br>"
                + "Period total: %{customdata[3]:,}<extra></extra>"
            ),
            meta={
                "granularity": granularity,
                "period_label": period_label,
                "max_count": int(max_count),
                "min_width": int(min_width),
            },
            name=title,
        )
    )

    height = max(
        theme.number("chart-staff-heatmap-height-min"),
        theme.number("chart-staff-heatmap-height-base")
        + theme.number("chart-staff-heatmap-row-height") * len(staff_order),
    )
    _base_layout(fig, title, height=height)
    fig.update_layout(
        height=height,
        margin=theme.margin("chart-margin-staff-heatmap"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
    )
    xaxis_kwargs: dict[str, object] = dict(
        title=x_title,
        categoryorder="array",
        categoryarray=col_labels,
        showgrid=False,
        showline=False,
        ticks="",
        automargin=True,
    )
    if tick_indices is not None:
        xaxis_kwargs["tickmode"] = "array"
        xaxis_kwargs["tickvals"] = [col_labels[idx] for idx in tick_indices]
        xaxis_kwargs["ticktext"] = [col_labels[idx] for idx in tick_indices]
    fig.update_xaxes(**xaxis_kwargs)
    fig.update_yaxes(
        title="",
        categoryorder="array",
        categoryarray=y_labels,
        autorange="reversed",
        showgrid=False,
        showline=False,
        ticks="",
        automargin=True,
    )

    on_accent = theme.value("on-accent")
    cell_font_size = (
        theme.number("chart-dense-label-size")
        if dense
        else theme.number("chart-small-label-size")
    )
    for y_label, counts, intensities in zip(y_labels, count_rows, z_rows):
        for col_label, count, intensity in zip(col_labels, counts, intensities):
            if count <= 0:
                continue
            fig.add_annotation(
                x=col_label,
                y=y_label,
                xref="x",
                yref="y",
                text=f"{count:,}",
                showarrow=False,
                font=dict(
                    color=on_accent if intensity >= 0.62 else TEXT,
                    size=cell_font_size,
                ),
            )

    fig.add_annotation(
        x=1.02,
        y=1.02,
        xref="paper",
        yref="paper",
        text="<b>Total</b>",
        showarrow=False,
        xanchor="left",
        yanchor="bottom",
        font=dict(color=MUTED, size=theme.number("chart-label-size")),
    )
    for y_label, row_total in zip(y_labels, row_totals):
        fig.add_annotation(
            x=1.02,
            y=y_label,
            xref="paper",
            yref="y",
            text=f"<b>{row_total:,}</b>" if row_total > 0 else "0",
            showarrow=False,
            xanchor="left",
            font=dict(
                color=TEXT if row_total > 0 else MUTED,
                size=theme.number("chart-label-size"),
            ),
        )

    missing_indices = [
        idx
        for idx, owner in enumerate(staff_order)
        if owner == content.MISSING_SUBMITTER
    ]
    if missing_indices and missing_indices[0] > 0:
        divider_y = missing_indices[0] - 0.5
        fig.add_shape(
            type="line",
            x0=0,
            x1=1,
            y0=divider_y,
            y1=divider_y,
            xref="paper",
            yref="y",
            layer="above",
            line=dict(color=theme.value("border-strong"), width=1, dash="dot"),
        )
    return fig


def _staff_activity_summary(
    count_rows: list[list[int]],
    col_hover_labels: list[str],
    *,
    period_key: str,
    staff_order: list[str] | None = None,
) -> str:
    total = sum(sum(row) for row in count_rows)
    if total <= 0:
        if period_key == "recent_30d":
            return "0 submissions in the last 30 days"
        return "No dated submissions in this period"
    if staff_order is not None and len(staff_order) == len(count_rows):
        active_staff = sum(
            1
            for owner, row in zip(staff_order, count_rows)
            if owner != content.MISSING_SUBMITTER and sum(row) > 0
        )
        has_missing_activity = any(
            owner == content.MISSING_SUBMITTER and sum(row) > 0
            for owner, row in zip(staff_order, count_rows)
        )
    else:
        active_staff = sum(1 for row in count_rows if sum(row) > 0)
        has_missing_activity = False
    if has_missing_activity:
        staff_label = (
            "active named submitter" if active_staff == 1 else "active named submitters"
        )
    else:
        staff_label = "active submitter" if active_staff == 1 else "active submitters"
    sub_label = "submission" if total == 1 else "submissions"
    col_totals = [
        sum(row[col_idx] for row in count_rows) for col_idx in range(len(col_hover_labels))
    ]
    parts = [f"{total:,} {sub_label}", f"{active_staff:,} {staff_label}"]
    if col_totals:
        peak_idx = max(range(len(col_totals)), key=lambda idx: col_totals[idx])
        peak_val = col_totals[peak_idx]
        if peak_val > 0:
            parts.append(f"Peak {col_hover_labels[peak_idx]} ({peak_val:,})")
    return " · ".join(parts)


def _submitted_by_date_activity_views(
    table: pd.DataFrame,
    *,
    staff_order: list[str] | None = None,
    generated_at: pd.Timestamp | None = None,
) -> tuple[dict[str, go.Figure], dict[str, str], str]:
    """Build period-sliced staff × date heatmap views, summaries, and default key."""
    title = content.CHART_CONTENT["submitted_by_date_activity"].title
    if table.empty or not {"owner", "submitted_date", "count"}.issubset(table.columns):
        return {"all": _empty_figure(title)}, {"all": "No dated submissions in this period"}, "all"

    frame = table[["owner", "submitted_date", "count"]].copy()
    frame["owner"] = frame["owner"].astype(str)
    frame["count"] = pd.to_numeric(frame["count"], errors="coerce").fillna(0).astype(int)
    frame["_date"] = pd.to_datetime(frame["submitted_date"], errors="coerce").dt.normalize()
    frame = frame.dropna(subset=["_date"])
    if frame.empty or frame["count"].sum() <= 0:
        return {"all": _empty_figure(title)}, {"all": "No dated submissions in this period"}, "all"

    if staff_order:
        observed = set(frame["owner"].unique())
        rows = list(staff_order) + sorted(
            observed - set(staff_order), key=lambda name: name.casefold()
        )
    else:
        totals = frame.groupby("owner", as_index=False)["count"].sum()
        rows = _ordered_submitters(totals)

    nonzero = frame.loc[frame["count"].gt(0)].copy()
    years = sorted({int(year) for year in nonzero["_date"].dt.year.unique()}, reverse=True)
    if not years:
        return {"all": _empty_figure(title)}, {"all": "No dated submissions in this period"}, "all"

    end_date = (
        dashboard_timestamp(generated_at).tz_localize(None).normalize()
        if generated_at is not None
        else pd.Timestamp(nonzero["_date"].max()).normalize()
    )

    def _monthly_view(slice_df: pd.DataFrame, *, key: str, multi_year: bool) -> tuple[go.Figure, str]:
        slice_months = slice_df.copy()
        slice_months["_month"] = slice_months["_date"].dt.to_period("M")
        first_month = slice_months["_month"].min().to_timestamp()
        last_month = slice_months["_month"].max().to_timestamp()
        months = pd.date_range(first_month, last_month, freq="MS")
        grouped = (
            slice_months.groupby(["owner", "_month"])["count"].sum().to_dict()
        )
        col_labels = [
            month.strftime("%b %y") if multi_year else month.strftime("%b")
            for month in months
        ]
        col_hover = [month.strftime("%b %Y") for month in months]
        count_rows = [
            [int(grouped.get((owner, month.to_period("M")), 0)) for month in months]
            for owner in rows
        ]
        tick_indices = None
        if len(col_labels) > 18:
            step = max(2, math.ceil(len(col_labels) / 12))
            tick_indices = list(range(0, len(col_labels), step))
            if tick_indices[-1] != len(col_labels) - 1:
                tick_indices.append(len(col_labels) - 1)
        fig = _build_staff_heatmap_figure(
            count_rows,
            col_labels,
            col_hover,
            rows,
            period_label="All years" if key == "all" else key,
            granularity="monthly",
            x_title="Submission month",
            tick_indices=tick_indices,
        )
        summary = _staff_activity_summary(
            count_rows, col_hover, period_key=key, staff_order=rows
        )
        return fig, summary

    def _recent_30d_view() -> tuple[go.Figure, str]:
        days = pd.date_range(end=end_date, periods=30, freq="D")
        start_date = days[0]
        recent_df = nonzero.loc[
            nonzero["_date"].ge(start_date) & nonzero["_date"].le(end_date)
        ]
        grouped = recent_df.groupby(["owner", "_date"])["count"].sum().to_dict()
        col_labels = [_format_month_day(day) for day in days]
        col_hover = [day.strftime("%Y-%m-%d") for day in days]
        count_rows = [
            [int(grouped.get((owner, day), 0)) for day in days]
            for owner in rows
        ]
        tick_indices = [0, 5, 10, 15, 20, 25, 29]
        fig = _build_staff_heatmap_figure(
            count_rows,
            col_labels,
            col_hover,
            rows,
            period_label="Last 30 days",
            granularity="daily",
            x_title=content.CHART_LABELS.submitted_date,
            tick_indices=tick_indices,
        )
        summary = _staff_activity_summary(
            count_rows, col_hover, period_key="recent_30d", staff_order=rows
        )
        return fig, summary

    views: dict[str, go.Figure] = {}
    summaries: dict[str, str] = {}
    if len(years) > 1:
        views["all"], summaries["all"] = _monthly_view(nonzero, key="all", multi_year=True)
    for year in years:
        year_key = str(year)
        year_df = nonzero.loc[nonzero["_date"].dt.year.eq(year)]
        views[year_key], summaries[year_key] = _monthly_view(
            year_df, key=year_key, multi_year=False
        )
    views["recent_30d"], summaries["recent_30d"] = _recent_30d_view()
    default_key = str(years[0])
    return views, summaries, default_key


def _submitted_by_date_heatmap(
    table: pd.DataFrame,
    *,
    staff_order: list[str] | None = None,
    generated_at: pd.Timestamp | None = None,
    period_key: str | None = None,
) -> go.Figure:
    views, _, default_key = _submitted_by_date_activity_views(
        table,
        staff_order=staff_order,
        generated_at=generated_at,
    )
    selected = period_key if period_key in views else default_key
    return views[selected]


def _workflow_aging_matrix_chart(
    table: pd.DataFrame,
    *,
    backlog_age_days: float = 7.0,
) -> go.Figure:
    title = content.CHART_CONTENT["workflow_aging_matrix"].title
    required_columns = {
        "step_name",
        "step_order",
        "aging_band",
        "band_order",
        "count",
        "step_total",
        "excluded_age_count",
    }
    if table.empty or not required_columns.issubset(table.columns):
        return _empty_figure(title)

    ordered = table.sort_values(["step_order", "band_order"], kind="stable").copy()
    steps = (
        ordered[
            [
                "step_name",
                "step_order",
                "step_total",
                "excluded_age_count",
            ]
        ]
        .drop_duplicates(subset=["step_order"], keep="first")
        .sort_values("step_order", kind="stable")
        .reset_index(drop=True)
    )
    if steps.empty:
        return _empty_figure(title)

    step_orders = list(steps["step_order"])
    step_names = [str(value) for value in steps["step_name"]]
    global_max = max(
        1,
        int(pd.to_numeric(ordered["count"], errors="coerce").fillna(0).max()),
    )
    count_rows: list[list[int]] = []
    for step_order in step_orders:
        step_cells = (
            ordered.loc[ordered["step_order"].eq(step_order)]
            .set_index("aging_band")
            .reindex(AGING_BAND_LABELS)
        )
        count_rows.append(
            pd.to_numeric(step_cells["count"], errors="coerce")
            .fillna(0)
            .astype(int)
            .tolist()
        )

    matrix_empty = theme.value("matrix-empty")
    band_span = 2.0
    composite_z = [
        [
            band_order * band_span
            + (0.32 + 0.68 * math.sqrt(count / global_max) if count > 0 else 0.0)
            for band_order, count in enumerate(counts)
        ]
        for counts in count_rows
    ]
    zmax = (len(AGING_BAND_LABELS) - 1) * band_span + 1.0
    colorscale: list[list[float | str]] = []
    for band_order, risk_color in enumerate(AGING_RISK_COLORS):
        band_start = band_order * band_span / zmax
        band_end = (band_order * band_span + 1.0) / zmax
        colorscale.extend(
            [
                [band_start, matrix_empty],
                [band_end, risk_color],
            ]
        )

    customdata = [
        [
            [
                step_name,
                int(step_total),
                int(excluded_age_count),
                int(count),
            ]
            for count in counts
        ]
        for step_name, step_total, excluded_age_count, counts in zip(
            step_names,
            steps["step_total"],
            steps["excluded_age_count"],
            count_rows,
        )
    ]
    fig = go.Figure(
        go.Heatmap(
            z=composite_z,
            x=list(AGING_BAND_LABELS),
            y=step_names,
            text=[
                [f"{count:,}" if count else "" for count in counts]
                for counts in count_rows
            ],
            texttemplate="%{text}",
            textfont=dict(color=TEXT, size=theme.number("chart-font-size")),
            customdata=customdata,
            colorscale=colorscale,
            zmin=0,
            zmax=zmax,
            showscale=False,
            showlegend=False,
            xgap=theme.number("chart-cell-gap"),
            ygap=theme.number("chart-cell-gap"),
            hoverongaps=False,
            hovertemplate=(
                content.CHART_LABELS.workflow_step
                + ": %{customdata[0]}<br>"
                + content.CHART_LABELS.aging_band
                + ": %{x}<br>"
                + content.CHART_LABELS.open_cases
                + ": %{customdata[3]:,}<br>"
                + content.CHART_LABELS.step_total
                + ": %{customdata[1]:,}<br>"
                + content.CHART_LABELS.age_unavailable
                + ": %{customdata[2]:,}<extra></extra>"
            ),
            meta={"global_max_count": global_max},
            name=title,
        )
    )

    height = max(theme.number("chart-aging-height-min"), theme.number("chart-aging-height-base") + theme.number("chart-aging-row-height") * len(steps))
    _base_layout(fig, title, height=height)
    fig.update_layout(
        margin=theme.margin("chart-margin-matrix"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
    )
    fig.update_xaxes(
        title="",
        side="top",
        categoryorder="array",
        categoryarray=list(AGING_BAND_LABELS),
        tickfont=dict(color=TEXT, size=theme.number("chart-label-size")),
        showgrid=False,
        automargin=True,
    )
    fig.update_yaxes(
        title="",
        categoryorder="array",
        categoryarray=step_names,
        tickmode="array",
        tickvals=step_names,
        ticktext=[_wrap_label(value, 28) for value in step_names],
        autorange="reversed",
        showgrid=False,
        automargin=True,
    )
    band_boundaries = {3.0: 0.5, 7.0: 1.5, 14.0: 2.5, 30.0: 3.5, 60.0: 4.5}
    divider_x = band_boundaries.get(float(backlog_age_days))
    if divider_x is not None:
        fig.add_shape(
            type="line",
            x0=divider_x,
            x1=divider_x,
            y0=-0.5,
            y1=len(steps) - 0.5,
            xref="x",
            yref="y",
            layer="above",
            line=dict(color=PRIMARY_DARK, width=1.5, dash="dash"),
        )
        fig.add_annotation(
            x=(divider_x - 0.5) / 2,
            y=1.16,
            xref="x",
            yref="paper",
            text=f"Under {backlog_age_days:g} days",
            showarrow=False,
            xanchor="center",
            yanchor="bottom",
            font=dict(color=MUTED, size=theme.number("chart-small-label-size")),
        )
        fig.add_annotation(
            x=(divider_x + len(AGING_BAND_LABELS) - 0.5) / 2,
            y=1.16,
            xref="x",
            yref="paper",
            text=f"{backlog_age_days:g}+ days",
            showarrow=False,
            xanchor="center",
            yanchor="bottom",
            font=dict(color=PRIMARY_DARK, size=theme.number("chart-small-label-size")),
        )
    fig.add_annotation(
        x=1.02,
        y=1.02,
        xref="paper",
        yref="paper",
        text=f"<b>{content.CHART_LABELS.step_total}</b>",
        showarrow=False,
        xanchor="left",
        yanchor="bottom",
        font=dict(color=MUTED, size=theme.number("chart-label-size")),
    )
    for step_name, step_total in zip(step_names, steps["step_total"]):
        fig.add_annotation(
            x=1.02,
            y=step_name,
            xref="paper",
            yref="y",
            text=f"<b>{int(step_total):,}</b>",
            showarrow=False,
            xanchor="left",
            font=dict(color=TEXT, size=theme.number("chart-font-size")),
        )
    return fig


def _sqrt_axis_ticks(
    maximum_days: float,
    *required_days: float,
) -> tuple[list[float], list[str]]:
    """Return square-root positions labeled in untransformed days."""

    candidates = {
        0.0,
        1.0,
        3.0,
        7.0,
        14.0,
        30.0,
        60.0,
        90.0,
        120.0,
        180.0,
        365.0,
        *[float(value) for value in required_days],
    }
    upper = max(1.0, float(maximum_days))
    larger_candidates = sorted(value for value in candidates if value >= upper)
    ceiling = (
        larger_candidates[0] if larger_candidates else math.ceil(upper / 365) * 365
    )
    days = sorted(
        value for value in candidates | {float(ceiling)} if 0 <= value <= ceiling
    )
    positions = [math.sqrt(value) for value in days]
    labels = [
        f"{value:g}" if not float(value).is_integer() else f"{int(value):,}"
        for value in days
    ]
    return positions, labels


def _age_idle_action_matrix_chart(table: pd.DataFrame) -> go.Figure:
    """Plot eligible open packages on transformed age and idle-time axes."""

    title = content.CHART_CONTENT["age_idle_action_matrix"].title
    required_columns = {
        "record_id",
        "step_name",
        "age_days",
        "idle_days",
        "last_activity_at",
        "action_bucket",
        "action_order",
    }
    if table.empty or not required_columns.issubset(table.columns):
        return _empty_figure(title)

    backlog_days = float(table.attrs.get("backlog_age_days", 7.0))
    bucket_labels = content.action_bucket_labels(backlog_days)
    old_days = float(table.attrs.get("old_age_days", 14.0))
    stale_days = float(table.attrs.get("stale_idle_days", 3.0))
    total_open = int(table.attrs.get("total_open_count", len(table)))
    valid_count = int(len(table))

    age_days = pd.to_numeric(table["age_days"], errors="coerce")
    idle_days = pd.to_numeric(table["idle_days"], errors="coerce")
    maximum_age = max(float(age_days.max()), old_days)
    maximum_idle = max(float(idle_days.max()), stale_days)
    x_tickvals, x_ticktext = _sqrt_axis_ticks(maximum_age, backlog_days, old_days)
    y_tickvals, y_ticktext = _sqrt_axis_ticks(maximum_idle, stale_days)
    x_max = max(x_tickvals) * 1.02
    y_max = max(y_tickvals) * 1.02
    backlog_x = math.sqrt(backlog_days)
    old_x = math.sqrt(old_days)
    stale_y = math.sqrt(stale_days)

    fig = go.Figure()
    known_order = {
        _category_key(step): index
        for index, step in enumerate(content.WORKFLOW_STEP_ORDER)
    }
    step_names = sorted(
        table["step_name"].drop_duplicates().tolist(),
        key=lambda name: (
            known_order.get(_category_key(name), len(known_order)),
            str(name).casefold(),
        ),
    )
    step_colors = _shaded_role_colors(step_names)
    for step_name, step_color in zip(step_names, step_colors):
        step_rows = table.loc[table["step_name"].eq(step_name)].copy()
        last_activity_labels = (
            dashboard_time_series(step_rows["last_activity_at"])
            .dt.strftime("%Y-%m-%d %I:%M %p %Z")
            .fillna("")
            .tolist()
        )
        customdata = [
            [
                str(row["record_id"]),
                str(row["step_name"]),
                format_one_decimal(row["age_days"]),
                format_one_decimal(row["idle_days"]),
                last_activity_label,
                str(row["action_bucket"]),
                bucket_labels[str(row["action_bucket"])],
            ]
            for (_, row), last_activity_label in zip(
                step_rows.iterrows(), last_activity_labels
            )
        ]
        fig.add_trace(
            go.Scatter(
                x=[math.sqrt(float(value)) for value in step_rows["age_days"]],
                y=[math.sqrt(float(value)) for value in step_rows["idle_days"]],
                mode="markers",
                name=str(step_name),
                legendgroup=str(step_name),
                marker=dict(
                    color=step_color,
                    symbol=["circle", "square", "diamond", "cross", "triangle-up", "star"][_category_index(step_name) % 6],
                    size=theme.number("chart-point-size"),
                    opacity=theme.number("chart-point-opacity"),
                    line=dict(
                        color=theme.value("surface"),
                        width=theme.number("chart-point-border-width"),
                    ),
                ),
                customdata=customdata,
                hovertemplate=(
                    content.CHART_LABELS.workflow_step
                    + ": %{customdata[1]}<br>"
                    + content.CHART_LABELS.age_since_step_submission
                    + ": %{customdata[2]}<br>"
                    + content.CHART_LABELS.idle_time
                    + ": %{customdata[3]}<br>"
                    + content.CHART_LABELS.last_activity
                    + ": %{customdata[4]}<br>"
                    + content.CHART_LABELS.action_group
                    + ": %{customdata[6]}<extra></extra>"
                ),
            )
        )

    fig.add_shape(
        type="rect",
        x0=backlog_x,
        x1=x_max,
        y0=stale_y,
        y1=y_max,
        fillcolor=theme.value("bucket-backlog-stale"),
        line=dict(width=0),
        layer="below",
    )

    threshold_lines = (
        dict(type="line", x0=backlog_x, x1=backlog_x, y0=0, y1=y_max),
        dict(type="line", x0=old_x, x1=old_x, y0=0, y1=y_max),
        dict(type="line", x0=0, x1=x_max, y0=stale_y, y1=stale_y),
    )
    for index, line in enumerate(threshold_lines):
        fig.add_shape(
            **line,
            line=dict(
                color=PRIMARY_DARK if index != 1 else MUTED,
                width=theme.number("chart-threshold-width" if index != 1 else "chart-aged-threshold-width"),
                dash=theme.value("chart-threshold-dash" if index != 1 else "chart-aged-threshold-dash"),
            ),
            layer="above",
        )

    fig.add_annotation(
        x=backlog_x,
        y=1,
        xref="x",
        yref="paper",
        text=f"Backlog >{backlog_days:g} days",
        showarrow=False,
        xanchor="right",
        yanchor="bottom",
        xshift=-6,
        yshift=4,
        font=dict(color=PRIMARY_DARK, size=theme.number("chart-small-label-size")),
    )
    fig.add_annotation(
        x=old_x,
        y=1,
        xref="x",
        yref="paper",
        text=f"{old_days:g}-day age reference",
        showarrow=False,
        xanchor="left",
        yanchor="bottom",
        xshift=6,
        yshift=4,
        font=dict(color=MUTED, size=theme.number("chart-small-label-size")),
    )
    fig.add_annotation(
        x=0.985,
        y=stale_y,
        xref="paper",
        yref="y",
        text=f"Idle ≥{stale_days:g} days",
        showarrow=False,
        xanchor="right",
        yanchor="bottom",
        yshift=4,
        font=dict(color=PRIMARY_DARK, size=theme.number("chart-small-label-size")),
    )

    _base_layout(fig, title, height=theme.number("chart-height-risk"))
    fig.update_layout(
        height=theme.number("chart-height-risk"),
        plot_bgcolor=theme.value("surface"),
        modebar=dict(
            bgcolor=theme.value("chart-paper"),
            color=MUTED,
            activecolor=PRIMARY_DARK,
        ),
        showlegend=False,
        margin=theme.margin("chart-margin-risk"),
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.2,
            xanchor="left",
            x=0,
            font=dict(size=theme.number("chart-label-size"), color=MUTED),
        ),
        hovermode="closest",
        meta={
            "valid_count": valid_count,
            "total_open_count": total_open,
            "backlog_age_days": backlog_days,
            "old_age_days": old_days,
            "stale_idle_days": stale_days,
            "axis_transform": "square_root",
        },
    )
    fig.update_xaxes(
        title=f"{content.CHART_LABELS.age_since_step_submission}",
        tickmode="array",
        tickvals=x_tickvals,
        ticktext=x_ticktext,
        range=[0, x_max],
        fixedrange=False,
        automargin=True,
    )
    fig.update_yaxes(
        title=f"{content.CHART_LABELS.idle_time}",
        tickmode="array",
        tickvals=y_tickvals,
        ticktext=y_ticktext,
        range=[0, y_max],
        fixedrange=False,
        automargin=True,
    )
    return fig


TREND_KEYS = {
    "closed_by_month", "daily_closures", "recent_closures", "backlog_trend", "age_trend",
}


def _trend_dimensions(key: str) -> tuple[float, dict[str, int]]:
    if key == "daily_closures":
        return theme.number("chart-height-trend-hero"), theme.margin("chart-margin-trend-daily")
    if key == "closed_by_month":
        return theme.number("chart-height-trend"), theme.margin("chart-margin-trend-monthly")
    if key == "recent_closures":
        return theme.number("chart-height-trend"), theme.margin("chart-margin-line")
    if key in {"backlog_trend", "age_trend"}:
        return theme.number("chart-height-trend-history"), theme.margin("chart-margin-trend-history")
    return theme.number("chart-height-trend"), theme.margin("chart-margin-trend")


def _view_has_mtd(view: go.Figure, key: str) -> bool:
    if key != "closed_by_month" or not view.data:
        return False
    ticktext = getattr(view.layout.xaxis, "ticktext", None)
    if ticktext is None:
        return False
    return any(str(label).endswith(content.COMMON.month_to_date_suffix) for label in ticktext)


def _trend_view_summary(view: go.Figure, key: str) -> str:
    """Format a concise tabular summary line for one trend chart view."""
    if not view.data:
        if key in {"backlog_trend", "age_trend"}:
            return "No saved history in this period"
        return "No completed cases in this period"

    if key == "daily_closures":
        bars = view.data[0]
        raw_y = () if bars.y is None else bars.y
        raw_x = () if bars.x is None else bars.x
        counts = [int(value) for value in raw_y if not pd.isna(value)]
        dates = [pd.Timestamp(value) for value in raw_x]
        if not counts:
            return "No completed cases in this period"
        total = sum(counts)
        peak_index = max(range(len(counts)), key=lambda idx: counts[idx])
        peak_count = counts[peak_index]
        peak_date = _format_month_day(dates[peak_index]) if peak_index < len(dates) else ""
        parts = [f"{total:,} completed"]
        if len(view.data) > 1:
            rolling_raw = () if view.data[1].y is None else view.data[1].y
            rolling_y = [float(value) for value in rolling_raw if not pd.isna(value)]
            if rolling_y:
                parts.append(f"{format_one_decimal(rolling_y[-1])}/day latest 7-day avg")
        if len(parts) == 1:
            day_label = "day" if len(counts) == 1 else "days"
            parts.append(f"across {len(counts):,} {day_label}")
        if peak_count > 0 and peak_date:
            parts.append(f"Peak {peak_count:,} ({peak_date})")
        return " · ".join(parts)

    if key == "closed_by_month":
        bars = view.data[0]
        raw_y = () if bars.y is None else bars.y
        counts = [int(value) for value in raw_y if not pd.isna(value)]
        raw_ticks = getattr(view.layout.xaxis, "ticktext", None)
        ticktext = [] if raw_ticks is None else list(raw_ticks)
        if not counts:
            return "No completed cases in this period"
        total = sum(counts)
        month_label = "month" if len(counts) == 1 else "months"
        parts = [f"{total:,} completed across {len(counts):,} {month_label}"]
        peak_index = max(range(len(counts)), key=lambda idx: counts[idx])
        peak_count = counts[peak_index]
        if peak_count > 0 and peak_index < len(ticktext):
            peak_label = str(ticktext[peak_index]).removesuffix(content.COMMON.month_to_date_suffix)
            parts.append(f"Peak {peak_label} ({peak_count:,})")
        return " · ".join(parts)

    if key == "backlog_trend":
        trace = view.data[0]
        raw_y = () if trace.y is None else trace.y
        values = [int(value) for value in raw_y if not pd.isna(value)]
        if not values:
            return "No saved history in this period"
        day_count = len(values)
        day_label = "saved day" if day_count == 1 else "saved days"
        if day_count == 1:
            return f"Latest {values[-1]:,} · 1 saved day"
        return f"Latest {values[-1]:,} · Peak {max(values):,} · {day_count:,} {day_label}"

    if key == "age_trend":
        trace = view.data[0]
        raw_values = [] if trace.y is None else list(trace.y)
        valid = [float(value) for value in raw_values if not pd.isna(value)]
        if not valid:
            return f"{content.COMMON.insufficient_data} for this period"
        latest_raw = raw_values[-1]
        latest_text = (
            format_one_decimal(latest_raw, suffix=" days")
            if not pd.isna(latest_raw)
            else content.COMMON.insufficient_data
        )
        if len(valid) == 1:
            return f"Latest {latest_text}"
        low_text = format_one_decimal(min(valid))
        high_text = format_one_decimal(max(valid), suffix=" days")
        return f"Latest {latest_text} · Range {low_text}–{high_text}"

    return ""


def _daily_closures_legend() -> str:
    return (
        '<ul class="trend-legend" aria-label="Chart series">'
        '<li><span class="trend-swatch" data-trend-series="daily" aria-hidden="true"></span>'
        f"{html.escape(content.CHART_LABELS.daily_closures)}</li>"
        '<li><span class="trend-swatch" data-trend-series="average" aria-hidden="true"></span>'
        f"{html.escape(content.CHART_LABELS.seven_day_average)}</li>"
        "</ul>"
    )


def _monthly_closures_legend(has_mtd: bool) -> str:
    hidden = "" if has_mtd else " hidden"
    return (
        '<ul class="trend-legend" aria-label="Monthly bar types">'
        '<li><span class="trend-swatch" data-trend-series="completed" aria-hidden="true"></span>'
        "Completed month</li>"
        f'<li data-trend-mtd-legend="true"{hidden}>'
        '<span class="trend-swatch" data-trend-series="mtd" aria-hidden="true"></span>'
        "Month to date (in progress)</li>"
        "</ul>"
    )


def _trend_meta_html(plot_id: str, summary: str, legend: str = "") -> str:
    if not summary and not legend:
        return ""
    summary_html = (
        f'<p class="trend-summary" data-trend-summary="{html.escape(plot_id, quote=True)}">'
        f"{html.escape(summary)}</p>"
        if summary
        else ""
    )
    return f'<div class="trend-meta-row">{summary_html}{legend}</div>'


def _trend_views(fig: go.Figure, key: str) -> dict[str, go.Figure]:
    """Slice already calculated series, keeping rolling averages and hover data intact."""
    height, margin = _trend_dimensions(key)
    fig.update_layout(
        height=height,
        margin={**margin, "autoexpand": key == "closed_by_month"},
    )
    views = {"all": fig}
    if key == "recent_closures" or not fig.data:
        return views
    years = sorted(
        {pd.Timestamp(date).year for trace in fig.data for date in trace.x}, reverse=True
    )
    meta = dict(fig.layout.meta or {})
    fill_color = meta.get("fill_color")
    ref_line = meta.get("reference_line")
    for year in years:
        view = go.Figure(fig)
        for original, trace in zip(fig.data, view.data):
            indices = [
                i for i, date in enumerate(original.x) if pd.Timestamp(date).year == year
            ]
            for field in ("x", "y", "text", "customdata"):
                values = getattr(original, field)
                if (values is not None and not isinstance(values, str)
                        and len(values) == len(original.x)):
                    setattr(trace, field, [values[i] for i in indices])
            if key == "closed_by_month":
                marker_colors = getattr(original.marker, "color", None)
                if isinstance(marker_colors, (list, tuple)) and len(marker_colors) == len(original.x):
                    trace.marker.color = [marker_colors[i] for i in indices]
                line_colors = getattr(original.marker.line, "color", None)
                if isinstance(line_colors, (list, tuple)) and len(line_colors) == len(original.x):
                    trace.marker.line.color = [line_colors[i] for i in indices]
                line_widths = getattr(original.marker.line, "width", None)
                if isinstance(line_widths, (list, tuple)) and len(line_widths) == len(original.x):
                    trace.marker.line.width = [line_widths[i] for i in indices]
        view.update_xaxes(autorange=True, range=None)
        if key == "daily_closures" and len(view.data) > 1:
            rolling_trace = view.data[1]
            rolling_trace.mode = "lines+markers" if len(rolling_trace.x) <= 14 else "lines"
        if key == "age_trend":
            view.layout.annotations = ()
            view.layout.shapes = ()
            view.update_yaxes(autorange=True, range=None)
            if all(pd.isna(value) for value in view.data[0].y):
                view.data[0].fill = "none"
                view.add_annotation(
                    text=meta.get("empty_message", content.COMMON.insufficient_data),
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=MUTED),
                )
            elif ref_line:
                _apply_age_reference_line(
                    view,
                    float(ref_line["value"]),
                    str(ref_line["label"]),
                    view.data[0].y,
                )
        if key == "closed_by_month":
            pairs = [
                (date, label)
                for date, label in zip(fig.layout.xaxis.tickvals, fig.layout.xaxis.ticktext)
                if pd.Timestamp(date).year == year
            ]
            view.update_xaxes(tickvals=[p[0] for p in pairs], ticktext=[p[1] for p in pairs])
            raw_y = () if view.data[0].y is None else view.data[0].y
            counts = [int(value) for value in raw_y if not pd.isna(value)]
            if counts and max(counts) > 0:
                view.update_yaxes(range=[0, max(counts) * 1.18])
            else:
                view.update_yaxes(autorange=True, range=None)
        elif key in {"backlog_trend", "age_trend"}:
            trace = view.data[0]
            trace.marker.size = _line_marker_sizes(trace.y)
            if fill_color is not None:
                raw_y = () if trace.y is None else trace.y
                has_valid = any(not pd.isna(value) for value in raw_y)
                if has_valid and not _has_internal_gaps(trace.y):
                    trace.fill = "tozeroy"
                    trace.fillcolor = fill_color
                else:
                    trace.fill = "none"
            view.update_xaxes(tickformat="%b %-d")
            dates = pd.DatetimeIndex(trace.x)
            view.update_xaxes(
                dtick=86400000 if (dates.max() - dates.min()).days <= 7 else None
            )
            if len(dates) == 1:
                day = pd.Timestamp(dates[0])
                view.update_xaxes(
                    autorange=False, tickvals=[day],
                    range=[day - pd.Timedelta(days=1), day + pd.Timedelta(days=1)],
                )
        views[str(year)] = view
    return views


def _trend_controls_parts(
    views: dict[str, go.Figure],
    key: str,
    context: content.PresentationContext = content.PresentationContext(),
) -> tuple[str, str]:
    """Return (header_controls_html, json_payload_script_html)."""
    years = [year for year in views if year != "all"]
    if not years:
        return "", ""
    title = html.escape(content.CHART_CONTENT[key].formatted(context).title)
    if len(years) == 1:
        return (
            '<div class="trend-year-controls">'
            f'<span class="trend-year-chip">{years[0]}</span></div>',
            "",
        )
    plot_id = f"plot-{key.replace('_', '-')}"
    buttons = "".join(
        f'<button type="button" class="trend-year-chip" data-trend-year="{year}" '
        f'aria-controls="{plot_id}" aria-pressed="{str(year == years[0]).lower()}">'
        f'{"All years" if year == "all" else year}</button>'
        for year in views
    )
    payload = _json_for_script(
        {
            year: {
                **json.loads(view.to_json()),
                "summary": _trend_view_summary(view, key),
                "hasMtd": _view_has_mtd(view, key),
            }
            for year, view in views.items()
        }
    )
    controls = (
        f'<div class="trend-year-controls" role="group" aria-label="Year for {title}">'
        f'<div class="trend-year-group">{buttons}</div>'
        '<span class="trend-year-status" role="status"></span></div>'
    )
    script = f'<script type="application/json" id="{plot_id}-years">{payload}</script>'
    return controls, script


def _trend_controls(
    views: dict[str, go.Figure], key: str,
    context: content.PresentationContext = content.PresentationContext(),
) -> str:
    controls, script = _trend_controls_parts(views, key, context)
    return controls + script


TREND_SCRIPT = """
<script>
(() => {
  const pending = new Set();
  const applyMinWidth = (plot, minWidth) => {
    const prev = plot.dataset.minWidth || '';
    if (typeof minWidth === 'number' && minWidth > 720) {
      const next = String(minWidth);
      plot.dataset.minWidth = next;
      plot.style.setProperty('--plot-min-width', next + 'px');
      return prev !== next;
    }
    delete plot.dataset.minWidth;
    plot.style.removeProperty('--plot-min-width');
    return prev !== '';
  };
  document.querySelectorAll('.trend-year-controls button[aria-pressed="true"]').forEach(button => {
    const plot = document.getElementById(button.getAttribute('aria-controls'));
    const script = plot && document.getElementById(plot.id + '-years');
    if (!plot || !script) return;
    const views = JSON.parse(script.textContent);
    const view = views[button.dataset.trendYear];
    if (view && typeof view.minWidth === 'number' && applyMinWidth(plot, view.minWidth)) {
      if (plot._fullLayout) Plotly.Plots.resize(plot).catch(() => {});
    }
  });
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-trend-year]');
    if (!button || button.getAttribute('aria-pressed') === 'true') return;
    const group = button.closest('.trend-year-controls');
    if (group.getAttribute('aria-busy') === 'true') return;
    const plot = document.getElementById(button.getAttribute('aria-controls'));
    const card = plot.closest('.chart-container');
    const views = JSON.parse(document.getElementById(plot.id + '-years').textContent);
    const view = views[button.dataset.trendYear];
    group.setAttribute('aria-busy', 'true');
    plot.dataset.pdfReady = 'false';
    const minWidthChanged = applyMinWidth(plot, view.minWidth);
    const update = Plotly.react(plot, view.data, view.layout, plot._context)
      .then(() => (minWidthChanged ? Plotly.Plots.resize(plot) : undefined))
      .then(() => {
      group.querySelectorAll('button').forEach(item =>
        item.setAttribute('aria-pressed', String(item === button)));
      group.querySelector('[role="status"]').textContent = '';
      if (card) {
        const summary = card.querySelector('[data-trend-summary]');
        if (summary && typeof view.summary === 'string') {
          summary.textContent = view.summary;
        }
        const mtdLegend = card.querySelector('[data-trend-mtd-legend]');
        if (mtdLegend) {
          mtdLegend.hidden = !view.hasMtd;
        }
      }
    }).catch(() => {
      group.querySelector('[role="status"]').textContent = 'Unable to change year. Try again.';
    }).finally(() => {
      group.removeAttribute('aria-busy');
      plot.dataset.pdfReady = 'true';
      document.dispatchEvent(new Event('dashboard-chart-ready'));
      pending.delete(update);
      document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', {detail: plot.id}));
    });
    pending.add(update);
  });
  document.addEventListener('dashboard-prepare-print', event => {
    event.detail.pending.push(Promise.all(Array.from(pending)));
  });
})();
</script>
"""


def _staff_activity_controls_parts(
    views: dict[str, go.Figure],
    summaries: dict[str, str],
    default_key: str,
    context: content.PresentationContext = content.PresentationContext(),
) -> tuple[str, str]:
    """Return (header_controls_html, json_payload_script_html) for staff activity."""
    if len(views) <= 1:
        return "", ""
    title = html.escape(
        content.CHART_CONTENT["submitted_by_date_activity"].formatted(context).title
    )
    plot_id = "plot-submitted-by-date-activity"

    def _period_label(key: str) -> str:
        if key == "all":
            return "All years"
        if key == "recent_30d":
            return "Last 30 days"
        return key

    buttons = "".join(
        f'<button type="button" class="trend-year-chip" data-trend-year="{key}" '
        f'aria-controls="{plot_id}" aria-pressed="{str(key == default_key).lower()}">'
        f"{html.escape(_period_label(key))}</button>"
        for key in views
    )
    payload = _json_for_script(
        {
            key: {
                **json.loads(view.to_json()),
                "summary": summaries.get(key, ""),
                "minWidth": (
                    int((view.data[0].meta or {}).get("min_width", 720))
                    if view.data
                    else 720
                ),
            }
            for key, view in views.items()
        }
    )
    controls = (
        f'<div class="trend-year-controls" role="group" aria-label="Period for {title}">'
        f'<div class="trend-year-group">{buttons}</div>'
        '<span class="trend-year-status" role="status"></span></div>'
    )
    script = f'<script type="application/json" id="{plot_id}-years">{payload}</script>'
    return controls, script


def _plot_components(
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
    *,
    df: pd.DataFrame | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    chart_content = {
        key: value.formatted(analytics.presentation)
        for key, value in content.CHART_CONTENT.items()
    }
    backlog_days = analytics.presentation.backlog_age_days
    staff_order = _ordered_submitters(analytics.chart_tables["submitted_by_workload"])
    canonical_owners = _canonical_submitter_map(
        analytics, df if df is not None else pd.DataFrame()
    )
    backlog_counts: dict[str, int] = {}
    if not analytics.backlog.empty:
        raw_backlog_owners = (
            analytics.backlog["owner"].tolist()
            if "owner" in analytics.backlog.columns
            else [None] * len(analytics.backlog)
        )
        for raw_owner in raw_backlog_owners:
            canonical = canonical_submitter(raw_owner, canonical_owners)
            backlog_counts[canonical] = backlog_counts.get(canonical, 0) + 1
    staff_activity_views, staff_activity_summaries, staff_activity_default = (
        _submitted_by_date_activity_views(
            analytics.chart_tables["submitted_by_date_activity"],
            staff_order=staff_order,
            generated_at=analytics.generated_at,
        )
    )
    figures = {
        "in_the_works_by_step": _workload_bar_chart(
            analytics.chart_tables["in_the_works_by_step"],
            "step_name",
            "count",
            chart_content["in_the_works_by_step"].title,
            value_label=content.CHART_LABELS.open_cases,
            color_dimension="workflow_role",
        ),
        "aging_by_step": _aging_by_step_chart(
            analytics.chart_tables["aging_by_step"],
            overall_age_days=analytics.snapshot_metrics["median_age_days"],
        ),
        "workflow_aging_matrix": _workflow_aging_matrix_chart(
            analytics.chart_tables["workflow_aging_matrix"],
            backlog_age_days=backlog_days,
        ),
        "age_idle_action_matrix": _age_idle_action_matrix_chart(
            analytics.chart_tables["age_idle_action_matrix"]
        ),
        "owner_workload": _workload_bar_chart(
            analytics.chart_tables["owner_workload"],
            "owner",
            "count",
            chart_content["owner_workload"].title,
            value_label=content.CHART_LABELS.open_cases,
            color_dimension="staff_uniform",
            category_order=analytics.team_members,
        ),
        "submitted_by_workload": _submitted_by_workload_chart(
            analytics.chart_tables["submitted_by_workload"],
            open_table=analytics.chart_tables["owner_workload"],
            backlog_counts=backlog_counts,
        ),
        "submitted_by_date_activity": staff_activity_views[staff_activity_default],
        "backlog_trend": _line_chart(
            history,
            "backlog_count",
            chart_content["backlog_trend"].title,
            content.CHART_LABELS.backlog,
            line_color=theme.value("trend-backlog-line"),
            fill_color=theme.value("trend-backlog-fill"),
        ),
        "daily_closures": _daily_closures_chart(
            analytics.chart_tables["daily_closures"]
        ),
        "closed_by_month": _closed_by_month_trend(
            analytics.chart_tables["closed_by_month"]
        ),
        "age_trend": _line_chart(
            history,
            "median_age_days",
            chart_content["age_trend"].title,
            content.CHART_LABELS.age_since_step_submission,
            one_decimal=True,
            coverage_columns=("age_valid_count", "age_total_count"),
            line_color=theme.value("trend-age-line"),
            fill_color=theme.value("trend-age-fill"),
            reference_line=(
                backlog_days,
                f"Backlog threshold ({backlog_days:g} days)",
            ),
        ),
        "recent_closures": _recent_closures_chart(
            analytics.chart_tables["daily_closures"],
            analytics.generated_at,
        ),
    }
    figures = {
        "overview_steps": _bar_chart(
            analytics.chart_tables["in_the_works_by_step"], "step_name", "count",
            "Open cases by workflow step", content.CHART_LABELS.open_cases,
            dynamic_height=True, color_dimension="workflow_role", largest_first=True,
        ),
        "overview_completions": _recent_closures_chart(
            analytics.chart_tables["daily_closures"],
            analytics.generated_at,
            height=theme.number("chart-height-overview-completions"),
        ),
        **figures,
    }
    divs: dict[str, str] = {}
    header_controls: dict[str, str] = {}
    data_history = _latest_daily_history(history)
    include_plotlyjs: bool | str = True
    for key, fig in figures.items():
        controls_script = ""
        meta_html = ""
        plot_id = f"plot-{key.replace('_', '-')}"
        if key in TREND_KEYS:
            views = _trend_views(fig, key)
            controls_html, controls_script = _trend_controls_parts(
                views, key, analytics.presentation
            )
            if controls_html:
                header_controls[key] = controls_html
            fig = list(views.values())[1] if len(views) > 1 else fig
            if key != "recent_closures":
                summary_text = _trend_view_summary(fig, key)
                legend_html = ""
                if key == "daily_closures" and fig.data:
                    legend_html = _daily_closures_legend()
                elif key == "closed_by_month" and fig.data:
                    legend_html = _monthly_closures_legend(_view_has_mtd(fig, key))
                meta_html = _trend_meta_html(plot_id, summary_text, legend_html)
        elif key == "submitted_by_date_activity":
            controls_html, controls_script = _staff_activity_controls_parts(
                staff_activity_views,
                staff_activity_summaries,
                staff_activity_default,
                analytics.presentation,
            )
            if controls_html:
                header_controls[key] = controls_html
            if fig.data:
                meta_html = _trend_meta_html(
                    plot_id,
                    staff_activity_summaries.get(staff_activity_default, ""),
                    _staff_heatmap_scale_html(),
                )
        divs[key] = to_html(
            fig,
            include_plotlyjs=include_plotlyjs,
            full_html=False,
            div_id=plot_id,
            post_script=(
                "document.getElementById('{plot_id}').dataset.pdfReady = 'true';"
                "document.dispatchEvent(new Event('dashboard-chart-ready'));"
            ),
            config={
                "responsive": True,
                "displaylogo": False,
                "displayModeBar": "hover",
                "modeBarButtonsToRemove": ["lasso2d", "select2d", "sendChartToCloud"],
            },
        )
        if key in TREND_KEYS or key in {
            "overview_steps",
            "overview_completions",
            "in_the_works_by_step",
            "owner_workload",
            "submitted_by_workload",
            "submitted_by_date_activity",
            "aging_by_step",
        }:
            divs[key] = '<div class="scrollable-chart" tabindex="0" role="region" aria-label="Chart; scroll horizontally on narrow screens">' + divs[key] + '</div>'
        if key == "age_idle_action_matrix" and fig.data:
            divs[key] = (
                '<div class="risk-chart-frame"><div class="risk-plot-scroll" tabindex="0" '
                'role="region" aria-label="Risk plot; scroll horizontally on narrow screens">'
                + divs[key]
                + "</div>"
                + '<p class="action-matrix-scale">Square-root scale on both axes to separate recent cases</p>'
                + _chart_category_list(fig, key)
                + "</div>"
            )
        if key in TREND_KEYS or key == "submitted_by_date_activity":
            divs[key] = meta_html + '<div class="trend-plot">' + divs[key] + '</div>' + controls_script
        title = 'Open cases by workflow step' if key == 'overview_steps' else chart_content.get(key, chart_content['recent_closures']).title
        divs[key] += chart_data(key, title, analytics, data_history, fig)
        include_plotlyjs = False
    divs["status_mix"] = (
        _status_mix_visual(analytics.chart_tables["status_mix"])
        + chart_data("status_mix", chart_content["status_mix"].title, analytics, data_history)
    )
    return divs, header_controls


def _plot_divs(
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
) -> dict[str, str]:
    divs, _ = _plot_components(analytics, history)
    return divs


CATEGORY_SCRIPT = """
<script>
document.addEventListener('click', async event => {
  const button = event.target.closest('.category-toggle');
  if (!button) return;
  const plot = document.getElementById(button.getAttribute('aria-controls'));
  const visible = button.getAttribute('aria-pressed') === 'true';
  button.setAttribute('aria-pressed', String(!visible));
  await Plotly.restyle(plot, {visible: visible ? 'legendonly' : true}, [Number(button.dataset.categoryIndex)]);
  document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', {detail: plot.id}));
});
</script>
"""


def _risk_swatch_svg(symbol: str, color: str) -> str:
    """Render a crisp vector swatch matching Plotly's marker shape and color."""
    escaped_color = html.escape(color, quote=True)
    escaped_symbol = html.escape(symbol, quote=True)
    shapes = {
        "circle": f'<circle cx="8" cy="8" r="5" fill="{escaped_color}"/>',
        "square": f'<rect x="3.5" y="3.5" width="9" height="9" rx="1" fill="{escaped_color}"/>',
        "diamond": f'<polygon points="8,2 14,8 8,14 2,8" fill="{escaped_color}"/>',
        "cross": (
            f'<path d="M6,2.5 H10 V6 H13.5 V10 H10 V13.5 H6 V10 H2.5 V6 H6 Z" '
            f'fill="{escaped_color}"/>'
        ),
        "triangle-up": f'<polygon points="8,2.5 14,13 2,13" fill="{escaped_color}"/>',
        "star": (
            f'<polygon points="8,1.8 9.8,5.8 14.2,6.2 10.9,9.1 11.9,13.4 '
            f'8,11.1 4.1,13.4 5.1,9.1 1.8,6.2 6.2,5.8" fill="{escaped_color}"/>'
        ),
    }
    shape = shapes.get(symbol, shapes["circle"])
    return (
        f'<svg class="category-swatch" viewBox="0 0 16 16" data-symbol="{escaped_symbol}" '
        f'aria-hidden="true" focusable="false">{shape}</svg>'
    )


def _chart_category_list(fig: go.Figure, key: str) -> str:
    """Accessible, printable legends derived from the rendered traces."""
    plot_id = f"plot-{key.replace('_', '-')}"
    rows = [
        (
            index,
            trace.name,
            str(trace.marker.color),
            str(trace.marker.symbol or "circle"),
            f"{len(trace.x):,}" if trace.x is not None else "",
        )
        for index, trace in enumerate(fig.data)
    ]
    items = "".join(
        f'<li><button type="button" class="category-toggle" aria-pressed="true" '
        f'aria-controls="{plot_id}" data-category-index="{index}" '
        f'data-category-label="{html.escape(str(label), quote=True)}" '
        f'data-category-kind="trace">'
        f"{_risk_swatch_svg(symbol, color)}"
        f'<span class="category-name">{html.escape(str(label))}</span>'
        f'<span class="category-count">{html.escape(count)}</span></button></li>'
        for index, label, color, symbol, count in rows
    )
    return f'<ul class="chart-category-list" aria-label="Chart categories">{items}</ul>'


def _eyebrow_html(text: str) -> str:
    return f'<span class="eyebrow">{html.escape(text)}</span>' if text.strip() else ""


def _help_control(label: str, help_text: str, *, help_id: str) -> str:
    about_label = content.COMMON.about_label_template.format(label=label)
    return f"""
      <span class="help-control">
        <button type="button" class="info-button" aria-label="{html.escape(about_label)}" aria-describedby="{html.escape(help_id)}"><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4m0-4h.01"/></svg></button>
        <span class="info-tooltip" id="{html.escape(help_id)}" role="tooltip">{html.escape(help_text)}</span>
      </span>
    """


def _kpi_html(analytics: AnalyticsBundle) -> str:
    cards = {}
    for index, kpi in enumerate(analytics.kpis, start=1):
        view_list = ""
        if kpi.key == "notable_observations":
            view_list = (
                '<a class="kpi-link" href="#problem-rows-table">'
                f"{html.escape(content.COMMON.view_list)} →</a>"
            )
        warning_caption = (
            f'<span class="kpi-warning">{html.escape(kpi.warning_caption)}</span>'
            if kpi.warning_caption
            else ""
        )
        cards[kpi.key] = f"""
        <div class="kpi" data-kpi="{kpi.key}">
          <div class="kpi-heading">
            <span class="kpi-label">{html.escape(kpi.label)}</span>
            {_help_control(kpi.label, kpi.help_text, help_id=f"kpi-help-{index}")}
          </div>
          <div class="kpi-value-row">
            <strong{' data-unavailable="true"' if kpi.value == content.COMMON.insufficient_data else ''}>{html.escape(kpi.value)}</strong>
            {view_list}
          </div>
          {warning_caption}
        </div>
        """
    threshold = f"{analytics.presentation.backlog_age_days:g}"
    backlog_label = f"Backlog · older than {threshold} days"
    cards["backlog"] = f'''
      <div class="kpi" data-kpi="backlog">
        <div class="kpi-heading"><span class="kpi-label">{html.escape(backlog_label)}</span>
          {_help_control(backlog_label, "Open cases older than the configured backlog threshold. Cases without a valid age are excluded.", help_id="kpi-help-backlog")}
        </div><div class="kpi-value-row"><strong>{analytics.snapshot_metrics["backlog_count"]:,}</strong></div>
      </div>'''
    primary = "".join(cards[key] for key in (
        "in_the_works", "backlog", "cases_closed_today", "notable_observations"))
    supporting = "".join(cards[key] for key in (
        "total_records", "total_cases_closed", "typical_wait_time", "typical_idle_time"))
    return (f'<div class="kpi-grid">{primary}'
            '<button type="button" id="toggle-supporting-metrics" class="guide-button" aria-controls="supporting-metrics" aria-expanded="true" hidden>More metrics</button>'
            f'<div id="supporting-metrics" class="supporting-metrics">{supporting}</div></div>')


def _overview_actions_html(analytics: AnalyticsBundle) -> str:
    table = analytics.chart_tables["age_idle_action_matrix"]
    risk_count = int(table["action_bucket"].eq("backlog_stale").sum())
    idle_days = f"{analytics.presentation.stale_idle_days:g}"
    risk_tag = 'a href="#action-group-backlog_stale"' if risk_count else 'div aria-disabled="true"'
    risk_close = "a" if risk_count else "div"
    risk_action = "Open case list →" if risk_count else "No matching cases"
    return f"""
      <article class="chart-container overview-actions" aria-labelledby="overview-actions-title">
        <div class="card-heading">
          <h2 id="overview-actions-title">Where to look next</h2>
          <p class="action-note">Groups can overlap. Waiting does not imply inaction.</p>
        </div>
        <div class="overview-actions-grid">
          <{risk_tag} class="overview-action overview-action-risk">
            <strong class="action-count">{risk_count:,}</strong>
            <span class="action-description">Backlog cases without activity for {idle_days}+ days
              <span class="action-link">{risk_action}</span>
            </span>
            <span class="action-key" aria-hidden="true">Enter ↵</span>
          </{risk_close}>
          <a class="overview-action" href="#problem-rows-table" data-reset-observations="true">
            <strong class="action-count">{len(analytics.exceptions):,}</strong>
            <span class="action-description">Cases with timing or data-quality observations
              <span class="action-link">Review all observations →</span>
            </span>
          </a>
        </div>
      </article>
    """


def _process_guide_html(
    context: content.PresentationContext = content.PresentationContext(),
) -> str:
    legend = content.WORKFLOW_LEGEND
    role_key = _role_legend_html([item.title for item in legend.items])
    phases_html = []
    for phase in content.WORKFLOW_PHASES:
        step_items = []
        for idx in phase.step_indices:
            item = legend.items[idx]
            role = _workflow_step_role(item.title)
            step_items.append(f"""
              <li class="legend-item" data-role="{html.escape(role)}">
                <span class="legend-number" aria-hidden="true">{idx + 1}</span>
                <div class="legend-step-body">
                  <h3>{html.escape(item.title)}</h3>
                  <p>{html.escape(item.description)}</p>
                </div>
              </li>
            """)
        phases_html.append(f"""
          <div class="legend-phase">
            <div class="legend-phase-header">
              <h3 class="legend-phase-title">{html.escape(phase.title)}</h3>
              <span class="legend-phase-range">{html.escape(phase.step_range)}</span>
            </div>
            <ol class="legend-steps">{"".join(step_items)}</ol>
            <div class="legend-phase-outcome">
              <span class="legend-outcome-node" aria-hidden="true">
                <svg class="legend-outcome-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M20 6 9 17l-5-5"/>
                </svg>
              </span>
              <div class="legend-outcome-body">
                <strong>{html.escape(phase.outcome_label)}</strong>
                <span>{html.escape(phase.outcome_note)}</span>
              </div>
            </div>
          </div>
        """)
    definitions_html = "\n".join(
        f"""
          <div class="guide-definition">
            <dt>{html.escape(definition.term)}</dt>
            <dd>{html.escape(definition.description_template)}</dd>
          </div>
        """
        for definition in (
            item.formatted(context) for item in content.PROCESS_GUIDE_DEFINITIONS
        )
    )
    eyebrow_html = (
        f'<span class="eyebrow">{html.escape(legend.eyebrow)}</span>'
        if legend.eyebrow
        else ""
    )
    return f"""
    <dialog class="workflow-guide" id="workflow-guide" aria-labelledby="workflow-legend-title">
      <div class="guide-header">
        <div class="guide-header-copy">
          {eyebrow_html}
          <h2 class="section-title" id="workflow-legend-title">{html.escape(legend.title)}</h2>
          <p class="guide-subtitle">{html.escape(legend.description)}</p>
        </div>
        <button type="button" class="guide-button guide-close-button" id="close-workflow-guide" autofocus>
          <svg class="guide-close-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="m6 6 12 12M6 18 18 6"/>
          </svg>
          <span>Close</span>
        </button>
      </div>
      <div class="guide-body">
        <section class="guide-workflow" aria-label="Workflow steps">
          {role_key}
          <div class="legend-phases">{"".join(phases_html)}</div>
        </section>
        <section class="guide-definitions" aria-labelledby="guide-definitions-title">
          <h3 id="guide-definitions-title">Key definitions</h3>
          <dl class="guide-definitions-grid">{definitions_html}</dl>
        </section>
        <section class="report-about" aria-labelledby="report-about-title">
          <div class="report-about-heading">
            <h3 id="report-about-title">About this report</h3>
            <span class="report-about-meta">{html.escape(content.PAGE.office_team)}</span>
          </div>
          <div class="report-about-body">
            {"".join(f"<p>{html.escape(paragraph)}</p>" for paragraph in content.PAGE.intro_paragraphs)}
          </div>
        </section>
      </div>
    </dialog>
    """


def _chart_card(
    div: str,
    chart_key: content.ChartKey,
    *,
    help_id: str,
    extra_class: str = "",
    header_link: str = "",
    header_controls: str = "",
    count_pill: str = "",
    lead_html: str = "",
    show_completion_note: bool = False,
    context: content.PresentationContext = content.PresentationContext(),
) -> str:
    chart_copy = content.CHART_CONTENT[chart_key].formatted(context)
    note = ""
    if show_completion_note:
        note = (
            '<p class="section-copy completion-date-note">'
            f"{html.escape(_completion_note_text(context))}</p>"
        )
    pill_html = (
        f'<span class="card-count-pill">{html.escape(count_pill)}</span>'
        if count_pill
        else ""
    )
    classes = "chart-container"
    if extra_class:
        classes = f"{classes} {extra_class}"
    return f"""
      <div class="{classes}" role="region" aria-label="{html.escape(chart_copy.title)}">
        <div class="card-heading">
          <h2>{html.escape(chart_copy.title)}</h2>
          {_help_control(chart_copy.title, chart_copy.help_text, help_id=help_id)}
          {pill_html}
          {header_controls}
          {header_link}
        </div>
        {lead_html}
        {note}
        {div}
      </div>
    """


def _json_for_script(value: object) -> str:
    """Serialize JSON without allowing source values to close a script tag."""

    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def _age_idle_action_matrix_card(
    div: str,
    table: pd.DataFrame,
) -> str:
    """Render action controls and an initially hidden case drilldown."""

    chart_copy = content.CHART_CONTENT["age_idle_action_matrix"].formatted(
        content.PresentationContext(
            backlog_age_days=float(table.attrs.get("backlog_age_days", 7)),
            old_age_days=float(table.attrs.get("old_age_days", 14)),
            stale_idle_days=float(table.attrs.get("stale_idle_days", 3)),
        )
    )
    total_open = int(table.attrs.get("total_open_count", len(table)))
    valid_count = int(len(table))
    excluded_count = max(0, total_open - valid_count)
    count_pill = (
        _count_pill_text(valid_count, "open case", "open cases")
        if excluded_count == 0
        else f"{valid_count:,} of {total_open:,} open cases"
    )
    exclusion_html = (
        '<p class="action-matrix-coverage">'
        f"{excluded_count:,} open {'case' if excluded_count == 1 else 'cases'} "
        "excluded for missing or invalid timing</p>"
        if excluded_count
        else ""
    )
    counts = table["action_bucket"].value_counts().to_dict()
    bucket_labels = content.action_bucket_labels(
        float(table.attrs.get("backlog_age_days", 7))
    )
    buttons = []
    for bucket in bucket_labels:
        count = int(counts.get(bucket, 0))
        share = f"{(count / valid_count if valid_count else 0):.1%}"
        disabled = " disabled" if count == 0 else ""
        buttons.append(f"""
            <button type="button" id="action-group-{html.escape(bucket)}" class="action-group-button action-group-{html.escape(bucket)}"
                    data-action-bucket="{html.escape(bucket)}"
                    aria-controls="age-idle-action-drilldown"
                    aria-pressed="false"{disabled}>
              <span class="action-group-heading">
                <span class="action-group-dot" aria-hidden="true"></span>
                <span class="action-group-label">{html.escape(bucket_labels[bucket])}</span>
              </span>
              <span class="action-group-values">
                <strong class="action-group-count">{count:,}</strong>
                <span class="action-group-share">{share}</span>
              </span>
            </button>
            """)

    last_activity_labels = (
        dashboard_time_series(table["last_activity_at"])
        .dt.strftime("%Y-%m-%d %I:%M %p %Z")
        .fillna("")
        .tolist()
    )
    record_ids = table["record_id"].tolist()
    item_labels = (
        table["item_label"].tolist()
        if "item_label" in table.columns
        else [""] * len(table)
    )
    step_names = table["step_name"].tolist()
    ages = table["age_days"].tolist()
    idles = table["idle_days"].tolist()
    buckets = table["action_bucket"].tolist()
    rows = [
        {
            "record_id": str(rec_id),
            "item_label": observation_value("item_label", label),
            "step_name": str(step),
            "age_days": float(age),
            "idle_days": float(idle),
            "age_label": format_one_decimal(age),
            "idle_label": format_one_decimal(idle),
            "last_activity_at": last_activity_label,
            "action_bucket": str(bucket),
        }
        for rec_id, label, step, age, idle, bucket, last_activity_label in zip(
            record_ids,
            item_labels,
            step_names,
            ages,
            idles,
            buckets,
            last_activity_labels,
        )
    ]
    matrix_data = _json_for_script(rows)
    return f"""
      <div class="chart-container action-matrix-card"
           role="region" aria-label="{html.escape(chart_copy.title)}">
        <div class="card-heading">
          <h2>{html.escape(chart_copy.title)}</h2>
          {_help_control(chart_copy.title, chart_copy.help_text, help_id="age-idle-action-matrix-help")}
          <span class="card-count-pill">{html.escape(count_pill)}</span>
        </div>
        {exclusion_html}
        <div class="action-matrix-controls" id="age-idle-action-controls"
             role="group" aria-label="Choose an action group to reveal cases by Package ID">
          {"".join(buttons)}
        </div>
        {div}
        <section class="action-matrix-drilldown" id="age-idle-action-drilldown"
                 aria-labelledby="age-idle-action-drilldown-title" hidden>
          <div class="action-drilldown-heading">
            <div>
              <h3 id="age-idle-action-drilldown-title">Selected cases</h3>
              <p id="age-idle-action-drilldown-summary" aria-live="polite"></p>
            </div>
            <button type="button" class="action-drilldown-clear" id="age-idle-action-clear">
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="m6 6 12 12M6 18 18 6"/>
              </svg>
              <span>Close</span>
            </button>
          </div>
          <div class="action-drilldown-scroll">
            <table class="data-table action-drilldown-table">
              <thead>
                <tr>
                  <th>{html.escape(content.CHART_LABELS.package_id)}</th>
                  <th>Item label</th>
                  <th>{html.escape(content.CHART_LABELS.workflow_step)}</th>
                  <th>{html.escape(content.CHART_LABELS.age_since_step_submission)}</th>
                  <th>{html.escape(content.CHART_LABELS.idle_time)}</th>
                  <th>{html.escape(content.CHART_LABELS.last_activity)}</th>
                </tr>
              </thead>
              <tbody id="age-idle-action-rows"></tbody>
            </table>
          </div>
        </section>
        <script type="application/json" id="age-idle-action-data">{matrix_data}</script>
        <script>
          (() => {{
            const source = document.getElementById("age-idle-action-data");
            const plot = document.getElementById("plot-age-idle-action-matrix");
            const controls = document.getElementById("age-idle-action-controls");
            const drilldown = document.getElementById("age-idle-action-drilldown");
            const title = document.getElementById("age-idle-action-drilldown-title");
            const summary = document.getElementById("age-idle-action-drilldown-summary");
            const body = document.getElementById("age-idle-action-rows");
            const clear = document.getElementById("age-idle-action-clear");
            const buttons = Array.from(
              controls.querySelectorAll("[data-action-bucket]")
            );
            const labels = {_json_for_script(bucket_labels)};
            const rows = source ? JSON.parse(source.textContent) : [];
            const scrollBehavior = () =>
              window.matchMedia("(prefers-reduced-motion: reduce)").matches
                ? "auto"
                : "smooth";

            const scrollToElement = (element, afterScroll) => {{
              window.requestAnimationFrame(() => {{
                element.scrollIntoView({{
                  behavior: scrollBehavior(),
                  block: "start",
                }});
                if (afterScroll) afterScroll();
              }});
            }};

            const sortRows = (values) => values.slice().sort((left, right) =>
              right.idle_days - left.idle_days ||
              right.age_days - left.age_days ||
              left.record_id.localeCompare(right.record_id)
            );

            const appendCell = (row, value) => {{
              const cell = document.createElement("td");
              cell.textContent = value;
              row.appendChild(cell);
            }};

            const renderRows = (
              values,
              heading,
              activeBucket,
              scrollToDrilldown = false
            ) => {{
              const selected = sortRows(values);
              body.replaceChildren();
              selected.forEach((record) => {{
                const row = document.createElement("tr");
                appendCell(row, record.record_id);
                appendCell(row, record.item_label);
                appendCell(row, record.step_name);
                appendCell(row, `${{record.age_label}} days`);
                appendCell(row, `${{record.idle_label}} days`);
                appendCell(row, record.last_activity_at);
                body.appendChild(row);
              }});
              buttons.forEach((button) => {{
                button.setAttribute(
                  "aria-pressed",
                  button.dataset.actionBucket === activeBucket ? "true" : "false"
                );
              }});
              title.textContent = heading;
              summary.textContent =
                `${{selected.length.toLocaleString()}} case${{selected.length === 1 ? "" : "s"}}`;
              drilldown.hidden = false;
              if (scrollToDrilldown) scrollToElement(drilldown);
            }};

            const selectBucket = (button, scroll) => {{
              const bucket = button.dataset.actionBucket;
              renderRows(
                rows.filter((record) => record.action_bucket === bucket),
                labels[bucket], bucket, scroll
              );
            }};
            buttons.forEach((button) => {{
              button.addEventListener("click", () => selectBucket(button, true));
              button.addEventListener("dashboard-select-action-group", () => selectBucket(button, false));
            }});

            if (plot && typeof plot.on === "function") {{
              plot.on("plotly_click", (event) => {{
                const point = event.points && event.points[0];
                const packageId = point && point.customdata && point.customdata[0];
                if (!packageId) return;
                const selected = rows.find(
                  (record) => record.record_id === String(packageId)
                );
                if (selected) {{
                  renderRows([selected], "Selected case", selected.action_bucket);
                }}
              }});
            }}

            clear.addEventListener("click", () => {{
              const activeButton =
                buttons.find(
                  (button) => button.getAttribute("aria-pressed") === "true"
                ) || buttons.find((button) => !button.disabled);
              drilldown.hidden = true;
              body.replaceChildren();
              buttons.forEach((button) => button.setAttribute("aria-pressed", "false"));
              scrollToElement(controls, () => {{
                if (activeButton) activeButton.focus({{ preventScroll: true }});
              }});
            }});
          }})();
        </script>
      </div>
    """


def _evaluation_type_count_pill(summary: pd.DataFrame) -> str:
    if summary.empty or "total_count" not in summary.columns:
        return _count_pill_text(0, "case", "cases")
    type_count = int(len(summary))
    total_cases = int(
        pd.to_numeric(summary["total_count"], errors="coerce").fillna(0).sum()
    )
    type_label = "type" if type_count == 1 else "types"
    case_label = "case" if total_cases == 1 else "cases"
    return f"{type_count:,} {type_label} · {total_cases:,} {case_label}"


def _evaluation_pct_cell(rate: object) -> str:
    """Render a right-aligned completion percentage with a quiet 48x6 inline bar."""
    if rate is None or pd.isna(rate):
        return '<td class="numeric-cell"><span class="metric-empty">—</span></td>'
    clamped = max(0.0, min(1.0, float(rate)))
    pct_text = format_one_decimal(clamped * 100.0, suffix="%", missing="—")
    fill_width = round(48.0 * clamped, 2)
    bar_svg = (
        '<svg class="eval-pct-bar" width="48" height="6" viewBox="0 0 48 6" aria-hidden="true" focusable="false">'
        '<rect class="eval-pct-track" x="0" y="0" width="48" height="6" rx="3"/>'
        f'<rect class="eval-pct-fill" x="0" y="0" width="{fill_width:.2f}" height="6" rx="3"/>'
        "</svg>"
    )
    return (
        '<td class="numeric-cell eval-pct-cell">'
        f'<span class="eval-pct-wrap">{bar_svg}<span class="eval-pct-value">{html.escape(pct_text)}</span></span>'
        "</td>"
    )


def _evaluation_timing_cell(
    median_days: object,
    valid_count: int | None,
    total_count: int,
) -> str:
    """Format one timing cell with conditional coverage notes and zero-case dashes."""
    if total_count <= 0:
        return (
            '<td class="metric-cell numeric-cell is-empty">'
            '<span class="metric-empty" aria-label="No cases">—</span></td>'
        )
    if pd.notna(median_days):
        formatted = format_one_decimal(
            median_days,
            suffix=" days",
            missing=content.COMMON.insufficient_data,
        )
        coverage_html = (
            f'<small class="metric-coverage">{int(valid_count):,}/{total_count:,} valid</small>'
            if valid_count is not None and int(valid_count) < total_count
            else ""
        )
        return (
            '<td class="metric-cell numeric-cell">'
            f'<span class="metric-value">{html.escape(formatted)}</span>'
            f"{coverage_html}</td>"
        )
    if valid_count is None:
        return (
            '<td class="metric-cell numeric-cell is-empty">'
            '<span class="metric-empty" aria-label="Unavailable">—</span></td>'
        )
    return (
        '<td class="metric-cell numeric-cell is-unavailable">'
        f'<span class="metric-value">{html.escape(content.COMMON.insufficient_data)}</span>'
        f'<small class="metric-coverage">{int(valid_count):,}/{total_count:,} valid</small></td>'
    )


def _evaluation_type_summary_html(summary: pd.DataFrame) -> str:
    table_copy = content.EVALUATION_TYPE_TABLE
    required_columns = {
        "evaluation_type",
        "total_count",
        "in_progress_count",
        "completed_count",
        "completion_rate",
        "backlog_count",
        "open_age_valid_count",
        "median_open_age_days",
        "completion_valid_count",
        "median_completion_days",
    }
    if summary.empty or not required_columns.issubset(summary.columns):
        return (
            '<div class="empty-table">' f"{html.escape(table_copy.empty_message)}</div>"
        )

    column_specs = (
        ("evaluation_type", "type", "text", "eval-col-type"),
        ("total_count", "total", "number", "numeric-col"),
        ("in_progress_count", "open", "number", "numeric-col"),
        ("completed_count", "completed", "number", "numeric-col"),
        ("completion_rate", "rate", "number", "numeric-col"),
        ("backlog_summary", "backlog", "number", "numeric-col"),
        ("median_open_age_summary", "open-age", "number", "numeric-col"),
        ("median_completion_summary", "completion", "number", "numeric-col"),
    )
    sort_icon = (
        '<svg class="table-sort-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false">'
        '<path class="sort-up" d="M5 6.5 8 3.5 11 6.5"/>'
        '<path class="sort-down" d="M5 9.5 8 12.5 11 9.5"/>'
        "</svg>"
    )
    headers = "".join(
        (
            f'<th scope="col" class="{col_class}" '
            f'aria-sort="{"descending" if column == "total_count" else "none"}">'
            f'<button type="button" class="table-sort-button" '
            f'data-sort-key="{sort_key}" data-sort-type="{sort_type}">'
            f"<span>{html.escape(table_copy.header_labels[column])}</span>"
            f"{sort_icon}</button></th>"
        )
        for column, sort_key, sort_type, col_class in column_specs
    )
    chevron_svg = (
        '<svg class="eval-type-chevron" viewBox="0 0 16 16" aria-hidden="true" focusable="false">'
        '<path d="m6 3.5 4.5 4.5L6 12.5"/>'
        "</svg>"
    )
    rows: list[str] = []
    for _, row in summary.iterrows():
        eval_type = str(row["evaluation_type"])
        total_count = int(row["total_count"])
        in_progress_count = int(row["in_progress_count"])
        completed_count = int(row["completed_count"])
        backlog_count = int(row["backlog_count"])
        backlog_class = (
            "numeric-cell backlog-cell is-backlog"
            if backlog_count > 0
            else "numeric-cell backlog-cell is-zero"
        )
        if in_progress_count > 0:
            name_inner = (
                f'<button type="button" class="eval-type-trigger" '
                f'data-eval-type="{html.escape(eval_type, quote=True)}" '
                'aria-controls="evaluation-type-drilldown" aria-expanded="false">'
                f'<span class="eval-type-label">{html.escape(eval_type)}</span>'
                f"{chevron_svg}</button>"
            )
            clickable_attr = ' data-clickable="true"'
        else:
            name_inner = f'<span class="eval-type-static">{html.escape(eval_type)}</span>'
            clickable_attr = ""

        sort_rate = (
            f"{float(row['completion_rate']):.6f}"
            if pd.notna(row["completion_rate"])
            else ""
        )
        sort_open_age = (
            f"{float(row['median_open_age_days']):.6f}"
            if pd.notna(row["median_open_age_days"]) and in_progress_count > 0
            else ""
        )
        sort_completion = (
            f"{float(row['median_completion_days']):.6f}"
            if pd.notna(row["median_completion_days"]) and completed_count > 0
            else ""
        )
        row_attrs = (
            f'data-eval-type="{html.escape(eval_type, quote=True)}"'
            f'{clickable_attr}'
            f' data-sort-type="{html.escape(eval_type.casefold(), quote=True)}"'
            f' data-sort-total="{total_count}"'
            f' data-sort-open="{in_progress_count}"'
            f' data-sort-completed="{completed_count}"'
            f' data-sort-rate="{sort_rate}"'
            f' data-sort-backlog="{backlog_count}"'
            f' data-sort-open-age="{sort_open_age}"'
            f' data-sort-completion="{sort_completion}"'
        )
        cells = [
            f'<th scope="row" class="evaluation-type-name">{name_inner}</th>',
            f'<td class="numeric-cell">{total_count:,}</td>',
            f'<td class="numeric-cell">{in_progress_count:,}</td>',
            f'<td class="numeric-cell">{completed_count:,}</td>',
            _evaluation_pct_cell(row["completion_rate"]),
            f'<td class="{backlog_class}">{backlog_count:,}</td>',
            _evaluation_timing_cell(
                row["median_open_age_days"],
                int(row["open_age_valid_count"]),
                in_progress_count,
            ),
            _evaluation_timing_cell(
                row["median_completion_days"],
                int(row["completion_valid_count"]),
                completed_count,
            ),
        ]
        rows.append(f"<tr {row_attrs}>{''.join(cells)}</tr>")

    footer_html = ""
    if len(summary) > 1:
        overall_total = int(
            pd.to_numeric(summary["total_count"], errors="coerce").fillna(0).sum()
        )
        overall_open = int(
            pd.to_numeric(summary["in_progress_count"], errors="coerce").fillna(0).sum()
        )
        overall_completed = int(
            pd.to_numeric(summary["completed_count"], errors="coerce").fillna(0).sum()
        )
        overall_backlog = int(
            pd.to_numeric(summary["backlog_count"], errors="coerce").fillna(0).sum()
        )
        overall_rate = (overall_completed / overall_total) if overall_total else None
        overall_backlog_class = (
            "numeric-cell backlog-cell is-backlog"
            if overall_backlog > 0
            else "numeric-cell backlog-cell is-zero"
        )
        overall_open_valid = summary.attrs.get("overall_open_age_valid_count")
        overall_open_median = summary.attrs.get("overall_median_open_age_days")
        overall_comp_valid = summary.attrs.get("overall_completion_valid_count")
        overall_comp_median = summary.attrs.get("overall_median_completion_days")
        footer_cells = [
            '<th scope="row" class="evaluation-type-name">All types</th>',
            f'<td class="numeric-cell">{overall_total:,}</td>',
            f'<td class="numeric-cell">{overall_open:,}</td>',
            f'<td class="numeric-cell">{overall_completed:,}</td>',
            _evaluation_pct_cell(overall_rate),
            f'<td class="{overall_backlog_class}">{overall_backlog:,}</td>',
            _evaluation_timing_cell(
                overall_open_median,
                overall_open_valid,
                overall_open,
            ),
            _evaluation_timing_cell(
                overall_comp_median,
                overall_comp_valid,
                overall_completed,
            ),
        ]
        footer_html = f"<tfoot><tr>{''.join(footer_cells)}</tr></tfoot>"

    return (
        '<table class="data-table evaluation-type-table">'
        f"<thead><tr>{headers}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>{footer_html}</table>"
    )


def _evaluation_type_card(analytics: AnalyticsBundle) -> str:
    """Render the Evaluation progress card with sorting and open-case drilldown."""
    table_copy = content.EVALUATION_TYPE_TABLE
    summary = analytics.chart_tables["evaluation_type_summary"]
    count_pill = _evaluation_type_count_pill(summary)
    backlog_days = f"{analytics.presentation.backlog_age_days:g}"
    table_markup = _evaluation_type_summary_html(summary)
    scope_text = _status_filter_scope_text(analytics.presentation)
    scope_html = (
        f'<p class="eval-scope-note">{html.escape(scope_text)}</p>'
        if scope_text
        else ""
    )

    if summary.empty:
        empty_meta = f'<div class="eval-table-meta">{scope_html}</div>' if scope_html else ""
        return f"""
      <div class="table-container evaluation-type-table-container" id="evaluation-type-summary-table" role="region" aria-label="{html.escape(table_copy.title)}">
        <div class="table-card-header">
          <div class="card-heading">
            <h2>{html.escape(table_copy.title)}</h2>
            {_help_control(table_copy.title, analytics.presentation.format(table_copy.help_text), help_id="evaluation-type-summary-table-help")}
            <span class="card-count-pill">{html.escape(count_pill)}</span>
          </div>
        </div>
        {empty_meta}
        <div class="table-scroll">{table_markup}</div>
      </div>
    """

    open_cases = analytics.in_the_works
    backlog_index = set(analytics.backlog.index) if not analytics.backlog.empty else set()
    drilldown_rows: list[dict[str, object]] = []
    if not open_cases.empty:
        last_activity_labels = (
            dashboard_time_series(open_cases["last_activity_at"])
            .dt.strftime("%Y-%m-%d %I:%M %p %Z")
            .fillna("")
            .tolist()
            if "last_activity_at" in open_cases.columns
            else [""] * len(open_cases)
        )
        age_vals = (
            pd.to_numeric(open_cases["age_days"], errors="coerce").tolist()
            if "age_days" in open_cases.columns
            else [float("nan")] * len(open_cases)
        )
        idle_vals = (
            pd.to_numeric(open_cases["idle_days"], errors="coerce").tolist()
            if "idle_days" in open_cases.columns
            else [float("nan")] * len(open_cases)
        )
        record_ids = (
            open_cases["record_id"].tolist()
            if "record_id" in open_cases.columns
            else [None] * len(open_cases)
        )
        item_labels = (
            open_cases["item_label"].tolist()
            if "item_label" in open_cases.columns
            else [None] * len(open_cases)
        )
        step_names = (
            open_cases["step_name"].tolist()
            if "step_name" in open_cases.columns
            else [None] * len(open_cases)
        )
        for idx, record_id, raw_label, raw_step, age_val, idle_val, last_activity_label in zip(
            open_cases.index.tolist(),
            record_ids,
            item_labels,
            step_names,
            age_vals,
            idle_vals,
            last_activity_labels,
        ):
            record_text = (
                content.COMMON.missing_value
                if record_id is None or pd.isna(record_id) or not str(record_id).strip()
                else str(record_id).strip()
            )
            drilldown_rows.append(
                {
                    "evaluation_type": _evaluation_type(raw_label),
                    "record_id": record_text,
                    "item_label": observation_value("item_label", raw_label),
                    "step_name": observation_value("step_name", raw_step),
                    "age_days": None if pd.isna(age_val) else float(age_val),
                    "idle_days": None if pd.isna(idle_val) else float(idle_val),
                    "age_label": format_one_decimal(age_val, suffix=" days", missing="—"),
                    "idle_label": format_one_decimal(idle_val, suffix=" days", missing="—"),
                    "last_activity_at": last_activity_label,
                    "is_backlog": idx in backlog_index,
                }
            )
    drilldown_json = _json_for_script(drilldown_rows)
    return f"""
      <div class="table-container evaluation-type-table-container" id="evaluation-type-summary-table" role="region" aria-label="{html.escape(table_copy.title)}">
        <div class="table-card-header">
          <div class="card-heading">
            <h2>{html.escape(table_copy.title)}</h2>
            {_help_control(table_copy.title, analytics.presentation.format(table_copy.help_text), help_id="evaluation-type-summary-table-help")}
            <span class="card-count-pill">{html.escape(count_pill)}</span>
          </div>
        </div>
        <div class="eval-table-meta">
          <p class="eval-table-hint">Click any column to sort or select an evaluation type to inspect open cases</p>
          {scope_html}
        </div>
        <div class="table-scroll" tabindex="0" role="region" aria-label="Evaluation progress table">
          {table_markup}
        </div>
        <section class="action-matrix-drilldown eval-type-drilldown" id="evaluation-type-drilldown"
                 aria-labelledby="evaluation-type-drilldown-title" hidden>
          <div class="action-drilldown-heading">
            <div>
              <h3 id="evaluation-type-drilldown-title">Selected evaluation type</h3>
              <p id="evaluation-type-drilldown-summary" aria-live="polite"></p>
            </div>
            <div class="eval-drilldown-actions">
              <div class="eval-drilldown-filters" role="group" aria-label="Filter open cases">
                <button type="button" class="eval-filter-button" data-eval-filter="all" aria-pressed="true">All open</button>
                <button type="button" class="eval-filter-button" data-eval-filter="backlog" aria-pressed="false">Backlog (&gt;{html.escape(backlog_days)} days)</button>
              </div>
              <button type="button" class="action-drilldown-clear" id="evaluation-type-drilldown-clear">
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="m6 6 12 12M6 18 18 6"/>
                </svg>
                <span>Close</span>
              </button>
            </div>
          </div>
          <div class="action-drilldown-scroll">
            <table class="data-table action-drilldown-table">
              <thead>
                <tr>
                  <th>{html.escape(content.CHART_LABELS.package_id)}</th>
                  <th>Item label</th>
                  <th>{html.escape(content.CHART_LABELS.workflow_step)}</th>
                  <th>{html.escape(content.CHART_LABELS.age_since_step_submission)}</th>
                  <th>{html.escape(content.CHART_LABELS.idle_time)}</th>
                  <th>{html.escape(content.CHART_LABELS.last_activity)}</th>
                </tr>
              </thead>
              <tbody id="evaluation-type-drilldown-rows"></tbody>
            </table>
          </div>
        </section>
        <script type="application/json" id="evaluation-type-drilldown-data">{drilldown_json}</script>
        <script>
          (() => {{
            const card = document.getElementById("evaluation-type-summary-table");
            if (!card) return;
            const table = card.querySelector(".evaluation-type-table");
            const tbody = table && table.querySelector("tbody");
            const sortButtons = Array.from(card.querySelectorAll(".table-sort-button"));
            const source = document.getElementById("evaluation-type-drilldown-data");
            const drilldown = document.getElementById("evaluation-type-drilldown");
            const title = document.getElementById("evaluation-type-drilldown-title");
            const summary = document.getElementById("evaluation-type-drilldown-summary");
            const rowsBody = document.getElementById("evaluation-type-drilldown-rows");
            const clearButton = document.getElementById("evaluation-type-drilldown-clear");
            const filterButtons = Array.from(card.querySelectorAll("[data-eval-filter]"));
            const openCases = source ? JSON.parse(source.textContent) : [];
            const backlogDays = {_json_for_script(backlog_days)};
            let selectedType = null;
            let activeFilter = "all";

            const scrollBehavior = () =>
              window.matchMedia("(prefers-reduced-motion: reduce)").matches
                ? "auto"
                : "smooth";

            const scrollToElement = (element, afterScroll) => {{
              window.requestAnimationFrame(() => {{
                element.scrollIntoView({{
                  behavior: scrollBehavior(),
                  block: "nearest",
                }});
                if (afterScroll) afterScroll();
              }});
            }};

            const attrName = (key) => "data-sort-" + key;

            const sortTable = (key, type, direction) => {{
              if (!tbody) return;
              const rows = Array.from(tbody.querySelectorAll("tr"));
              rows.sort((left, right) => {{
                const rawLeft = left.getAttribute(attrName(key)) || "";
                const rawRight = right.getAttribute(attrName(key)) || "";
                if (type === "number") {{
                  const leftMissing = rawLeft === "";
                  const rightMissing = rawRight === "";
                  if (leftMissing && rightMissing) {{
                    return (left.getAttribute("data-sort-type") || "").localeCompare(
                      right.getAttribute("data-sort-type") || ""
                    );
                  }}
                  if (leftMissing) return 1;
                  if (rightMissing) return -1;
                  const diff = Number(rawLeft) - Number(rawRight);
                  if (diff !== 0) return direction === "ascending" ? diff : -diff;
                }} else {{
                  const diff = rawLeft.localeCompare(rawRight);
                  if (diff !== 0) return direction === "ascending" ? diff : -diff;
                }}
                return (left.getAttribute("data-sort-type") || "").localeCompare(
                  right.getAttribute("data-sort-type") || ""
                );
              }});
              rows.forEach((row) => tbody.appendChild(row));
              sortButtons.forEach((button) => {{
                const header = button.closest("th");
                if (!header) return;
                header.setAttribute(
                  "aria-sort",
                  button.dataset.sortKey === key ? direction : "none"
                );
              }});
            }};

            sortButtons.forEach((button) => {{
              button.addEventListener("click", () => {{
                const header = button.closest("th");
                const current = header ? header.getAttribute("aria-sort") : "none";
                const key = button.dataset.sortKey;
                const type = button.dataset.sortType;
                let next;
                if (current === "none") {{
                  next = type === "text" ? "ascending" : "descending";
                }} else {{
                  next = current === "descending" ? "ascending" : "descending";
                }}
                sortTable(key, type, next);
              }});
            }});

            const sortCases = (values) => values.slice().sort((left, right) => {{
              const leftAge = left.age_days === null ? -Infinity : left.age_days;
              const rightAge = right.age_days === null ? -Infinity : right.age_days;
              if (rightAge !== leftAge) return rightAge - leftAge;
              const leftIdle = left.idle_days === null ? -Infinity : left.idle_days;
              const rightIdle = right.idle_days === null ? -Infinity : right.idle_days;
              if (rightIdle !== leftIdle) return rightIdle - leftIdle;
              return left.record_id.localeCompare(right.record_id);
            }});

            const appendCell = (row, value) => {{
              const cell = document.createElement("td");
              cell.textContent = value;
              row.appendChild(cell);
            }};

            const syncRowSelection = (activeType) => {{
              if (!tbody) return;
              tbody.querySelectorAll("tr").forEach((row) => {{
                const isSelected = activeType !== null && row.dataset.evalType === activeType;
                row.classList.toggle("is-selected", isSelected);
                const trigger = row.querySelector(".eval-type-trigger");
                if (trigger) trigger.setAttribute("aria-expanded", String(isSelected));
              }});
            }};

            const renderDrilldown = (evalType, filter, shouldScroll) => {{
              const allTypeCases = openCases.filter((item) => item.evaluation_type === evalType);
              const backlogCases = allTypeCases.filter((item) => item.is_backlog);
              const chosenFilter = filter === "backlog" && backlogCases.length > 0 ? "backlog" : "all";
              const visible = sortCases(chosenFilter === "backlog" ? backlogCases : allTypeCases);
              selectedType = evalType;
              activeFilter = chosenFilter;

              rowsBody.replaceChildren();
              visible.forEach((record) => {{
                const row = document.createElement("tr");
                appendCell(row, record.record_id);
                appendCell(row, record.item_label);
                appendCell(row, record.step_name);
                appendCell(row, record.age_label);
                appendCell(row, record.idle_label);
                appendCell(row, record.last_activity_at);
                rowsBody.appendChild(row);
              }});

              filterButtons.forEach((button) => {{
                const mode = button.dataset.evalFilter;
                if (mode === "all") {{
                  button.textContent = `All open (${{allTypeCases.length.toLocaleString()}})`;
                  button.disabled = allTypeCases.length === 0;
                }} else {{
                  button.textContent = `Backlog (>${{backlogDays}} days) (${{backlogCases.length.toLocaleString()}})`;
                  button.disabled = backlogCases.length === 0;
                }}
                button.setAttribute("aria-pressed", String(mode === chosenFilter));
              }});

              title.textContent = evalType;
              summary.textContent =
                chosenFilter === "backlog"
                  ? `Showing ${{visible.length.toLocaleString()}} backlog case${{visible.length === 1 ? "" : "s"}} of ${{allTypeCases.length.toLocaleString()}} open`
                  : `${{visible.length.toLocaleString()}} open case${{visible.length === 1 ? "" : "s"}} · ${{backlogCases.length.toLocaleString()}} in backlog`;
              drilldown.hidden = false;
              syncRowSelection(evalType);
              if (shouldScroll) scrollToElement(drilldown);
            }};

            const closeDrilldown = (restoreFocus) => {{
              const prevType = selectedType;
              selectedType = null;
              drilldown.hidden = true;
              rowsBody.replaceChildren();
              syncRowSelection(null);
              if (restoreFocus && prevType && tbody) {{
                const trigger = Array.from(tbody.querySelectorAll(".eval-type-trigger")).find(
                  (button) => button.dataset.evalType === prevType
                );
                if (trigger) trigger.focus({{ preventScroll: true }});
              }}
            }};

            if (tbody) {{
              tbody.addEventListener("click", (event) => {{
                const trigger = event.target.closest(".eval-type-trigger");
                if (trigger) {{
                  const type = trigger.dataset.evalType;
                  if (selectedType === type) closeDrilldown(false);
                  else renderDrilldown(type, "all", true);
                  return;
                }}
                if (window.getSelection && String(window.getSelection()).trim()) return;
                const row = event.target.closest('tr[data-clickable="true"]');
                if (!row) return;
                const type = row.dataset.evalType;
                if (selectedType === type) closeDrilldown(false);
                else renderDrilldown(type, "all", true);
              }});
            }}

            filterButtons.forEach((button) => {{
              button.addEventListener("click", () => {{
                if (!selectedType || button.disabled) return;
                renderDrilldown(selectedType, button.dataset.evalFilter, false);
              }});
            }});

            if (clearButton) {{
              clearButton.addEventListener("click", () => closeDrilldown(true));
            }}
          }})();
        </script>
      </div>
    """


def _staff_volume_count_pill(table: pd.DataFrame) -> str:
    if table.empty or not {"owner", "count"}.issubset(table.columns):
        return _count_pill_text(0, "case", "cases")
    owners = table["owner"].astype(str)
    is_missing = owners.eq(content.MISSING_SUBMITTER)
    has_missing = bool(is_missing.any())
    named_count = int((~is_missing).sum())
    total_cases = int(pd.to_numeric(table["count"], errors="coerce").fillna(0).sum())
    if has_missing:
        staff_label = "named submitter" if named_count == 1 else "named submitters"
    else:
        staff_label = "submitter" if named_count == 1 else "submitters"
    case_label = "case" if total_cases == 1 else "cases"
    return f"{named_count:,} {staff_label} · {total_cases:,} {case_label}"


def _staff_volume_card(
    div: str,
    analytics: AnalyticsBundle,
    df: pd.DataFrame,
) -> str:
    """Render the stacked Submission volume by staff card with inline open-case drilldown."""
    chart_copy = content.CHART_CONTENT["submitted_by_workload"].formatted(
        analytics.presentation
    )
    workload = analytics.chart_tables["submitted_by_workload"]
    open_table = analytics.chart_tables["owner_workload"]
    count_pill = _staff_volume_count_pill(workload)
    backlog_days = f"{analytics.presentation.backlog_age_days:g}"

    staff_order = _ordered_submitters(workload)
    canonical_owners = _canonical_submitter_map(analytics, df)
    total_cases = (
        int(pd.to_numeric(workload["count"], errors="coerce").fillna(0).sum())
        if not workload.empty and "count" in workload.columns
        else 0
    )
    open_map = (
        dict(
            zip(
                open_table["owner"].astype(str),
                pd.to_numeric(open_table["count"], errors="coerce").fillna(0).astype(int),
            )
        )
        if not open_table.empty and {"owner", "count"}.issubset(open_table.columns)
        else {}
    )
    open_total = sum(int(open_map.get(owner, 0)) for owner in staff_order)
    completed_total = max(0, total_cases - open_total)

    inspect_options = "".join(
        f'<option value="{html.escape(owner, quote=True)}">'
        f"{html.escape(owner)} ({int(open_map[owner]):,} open)</option>"
        for owner in staff_order
        if int(open_map.get(owner, 0)) > 0
    )
    inspect_html = (
        '<div class="staff-inspect-control">'
        '<select class="staff-inspect-select" id="staff-volume-inspect" '
        'aria-label="Inspect open cases by submitter">'
        '<option value="">Inspect open cases…</option>'
        f"{inspect_options}</select></div>"
        if inspect_options
        else ""
    )
    legend_html = (
        '<ul class="staff-legend" aria-label="Case status series">'
        '<li><span class="staff-swatch" data-staff-series="open" aria-hidden="true"></span>Open</li>'
        '<li><span class="staff-swatch" data-staff-series="completed" aria-hidden="true"></span>Completed</li>'
        "</ul>"
    )
    meta_html = (
        '<div class="staff-volume-meta">'
        '<div class="staff-volume-summary-group">'
        f'<p class="trend-summary">{open_total:,} open · {completed_total:,} completed</p>'
        f"{legend_html}</div>"
        f"{inspect_html}</div>"
        if total_cases > 0
        else ""
    )

    open_cases = analytics.in_the_works
    backlog_index = set(analytics.backlog.index) if not analytics.backlog.empty else set()
    drilldown_rows: list[dict[str, object]] = []
    if not open_cases.empty:
        raw_open_owners = (
            open_cases["owner"].tolist()
            if "owner" in open_cases.columns
            else [None] * len(open_cases)
        )
        normalized_owners = [
            canonical_submitter(raw_owner, canonical_owners)
            for raw_owner in raw_open_owners
        ]
        last_activity_labels = (
            dashboard_time_series(open_cases["last_activity_at"])
            .dt.strftime("%Y-%m-%d %I:%M %p %Z")
            .fillna("")
            .tolist()
            if "last_activity_at" in open_cases.columns
            else [""] * len(open_cases)
        )
        age_vals = (
            pd.to_numeric(open_cases["age_days"], errors="coerce").tolist()
            if "age_days" in open_cases.columns
            else [float("nan")] * len(open_cases)
        )
        idle_vals = (
            pd.to_numeric(open_cases["idle_days"], errors="coerce").tolist()
            if "idle_days" in open_cases.columns
            else [float("nan")] * len(open_cases)
        )
        record_ids = (
            open_cases["record_id"].tolist()
            if "record_id" in open_cases.columns
            else [None] * len(open_cases)
        )
        item_labels = (
            open_cases["item_label"].tolist()
            if "item_label" in open_cases.columns
            else [None] * len(open_cases)
        )
        step_names = (
            open_cases["step_name"].tolist()
            if "step_name" in open_cases.columns
            else [None] * len(open_cases)
        )
        for idx, record_id, raw_label, raw_step, age_val, idle_val, owner_name, last_activity_label in zip(
            open_cases.index.tolist(),
            record_ids,
            item_labels,
            step_names,
            age_vals,
            idle_vals,
            normalized_owners,
            last_activity_labels,
        ):
            canonical_owner = owner_name
            record_text = (
                content.COMMON.missing_value
                if record_id is None or pd.isna(record_id) or not str(record_id).strip()
                else str(record_id).strip()
            )
            drilldown_rows.append(
                {
                    "owner": canonical_owner,
                    "record_id": record_text,
                    "item_label": observation_value("item_label", raw_label),
                    "step_name": observation_value("step_name", raw_step),
                    "age_days": None if pd.isna(age_val) else float(age_val),
                    "idle_days": None if pd.isna(idle_val) else float(idle_val),
                    "age_label": format_one_decimal(age_val, suffix=" days", missing="—"),
                    "idle_label": format_one_decimal(idle_val, suffix=" days", missing="—"),
                    "last_activity_at": last_activity_label,
                    "is_backlog": idx in backlog_index,
                }
            )
    drilldown_json = _json_for_script(drilldown_rows)

    return f"""
      <div class="chart-container staff-volume-card" id="staff-volume-card"
           role="region" aria-label="{html.escape(chart_copy.title)}">
        <div class="card-heading">
          <h2>{html.escape(chart_copy.title)}</h2>
          {_help_control(chart_copy.title, chart_copy.help_text, help_id="submitted-by-workload-help")}
          <span class="card-count-pill">{html.escape(count_pill)}</span>
        </div>
        {meta_html}
        <p class="staff-inspect-status" id="staff-volume-status" role="status" aria-live="polite"></p>
        {div}
        <section class="action-matrix-drilldown staff-volume-drilldown" id="staff-volume-drilldown"
                 aria-labelledby="staff-volume-drilldown-title" hidden>
          <div class="action-drilldown-heading">
            <div>
              <h3 id="staff-volume-drilldown-title">Selected submitter</h3>
              <p id="staff-volume-drilldown-summary" aria-live="polite"></p>
            </div>
            <div class="eval-drilldown-actions">
              <div class="eval-drilldown-filters" role="group" aria-label="Filter open cases">
                <button type="button" class="eval-filter-button" data-staff-filter="all" aria-pressed="true">All open</button>
                <button type="button" class="eval-filter-button" data-staff-filter="backlog" aria-pressed="false">Backlog (&gt;{html.escape(backlog_days)} days)</button>
              </div>
              <button type="button" class="action-drilldown-clear" id="staff-volume-drilldown-clear">
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="m6 6 12 12M6 18 18 6"/>
                </svg>
                <span>Close</span>
              </button>
            </div>
          </div>
          <div class="action-drilldown-scroll">
            <table class="data-table action-drilldown-table">
              <thead>
                <tr>
                  <th>{html.escape(content.CHART_LABELS.package_id)}</th>
                  <th>Item label</th>
                  <th>{html.escape(content.CHART_LABELS.workflow_step)}</th>
                  <th>{html.escape(content.CHART_LABELS.age_since_step_submission)}</th>
                  <th>{html.escape(content.CHART_LABELS.idle_time)}</th>
                  <th>{html.escape(content.CHART_LABELS.last_activity)}</th>
                </tr>
              </thead>
              <tbody id="staff-volume-drilldown-rows"></tbody>
            </table>
          </div>
        </section>
        <script type="application/json" id="staff-volume-drilldown-data">{drilldown_json}</script>
        <script>
          (() => {{
            const card = document.getElementById("staff-volume-card");
            if (!card) return;
            const plot = document.getElementById("plot-submitted-by-workload");
            const select = document.getElementById("staff-volume-inspect");
            const status = document.getElementById("staff-volume-status");
            const source = document.getElementById("staff-volume-drilldown-data");
            const drilldown = document.getElementById("staff-volume-drilldown");
            const title = document.getElementById("staff-volume-drilldown-title");
            const summary = document.getElementById("staff-volume-drilldown-summary");
            const rowsBody = document.getElementById("staff-volume-drilldown-rows");
            const clearButton = document.getElementById("staff-volume-drilldown-clear");
            const filterButtons = Array.from(card.querySelectorAll("[data-staff-filter]"));
            const openCases = source ? JSON.parse(source.textContent) : [];
            const backlogDays = {_json_for_script(backlog_days)};
            let selectedOwner = null;

            const scrollBehavior = () =>
              window.matchMedia("(prefers-reduced-motion: reduce)").matches
                ? "auto"
                : "smooth";

            const scrollToElement = (element, afterScroll) => {{
              window.requestAnimationFrame(() => {{
                element.scrollIntoView({{
                  behavior: scrollBehavior(),
                  block: "nearest",
                }});
                if (afterScroll) afterScroll();
              }});
            }};

            const sortCases = (values) => values.slice().sort((left, right) => {{
              const leftAge = left.age_days === null ? -Infinity : left.age_days;
              const rightAge = right.age_days === null ? -Infinity : right.age_days;
              if (rightAge !== leftAge) return rightAge - leftAge;
              const leftIdle = left.idle_days === null ? -Infinity : left.idle_days;
              const rightIdle = right.idle_days === null ? -Infinity : right.idle_days;
              if (rightIdle !== leftIdle) return rightIdle - leftIdle;
              return left.record_id.localeCompare(right.record_id);
            }});

            const appendCell = (row, value) => {{
              const cell = document.createElement("td");
              cell.textContent = value;
              row.appendChild(cell);
            }};

            const closeDrilldown = (restoreFocus) => {{
              selectedOwner = null;
              drilldown.hidden = true;
              rowsBody.replaceChildren();
              if (select) select.value = "";
              if (status) status.textContent = "";
              if (restoreFocus && select) select.focus({{ preventScroll: true }});
            }};

            const renderDrilldown = (owner, filter, shouldScroll) => {{
              const allOwnerCases = openCases.filter((item) => item.owner === owner);
              if (!allOwnerCases.length) {{
                selectedOwner = null;
                drilldown.hidden = true;
                rowsBody.replaceChildren();
                if (select) select.value = "";
                if (status) status.textContent = `All cases for ${{owner}} are completed`;
                return;
              }}
              if (status) status.textContent = "";
              const backlogCases = allOwnerCases.filter((item) => item.is_backlog);
              const chosenFilter = filter === "backlog" && backlogCases.length > 0 ? "backlog" : "all";
              const visible = sortCases(chosenFilter === "backlog" ? backlogCases : allOwnerCases);
              selectedOwner = owner;
              if (select) select.value = owner;

              rowsBody.replaceChildren();
              visible.forEach((record) => {{
                const row = document.createElement("tr");
                appendCell(row, record.record_id);
                appendCell(row, record.item_label);
                appendCell(row, record.step_name);
                appendCell(row, record.age_label);
                appendCell(row, record.idle_label);
                appendCell(row, record.last_activity_at);
                rowsBody.appendChild(row);
              }});

              filterButtons.forEach((button) => {{
                const mode = button.dataset.staffFilter;
                if (mode === "all") {{
                  button.textContent = `All open (${{allOwnerCases.length.toLocaleString()}})`;
                  button.disabled = allOwnerCases.length === 0;
                }} else {{
                  button.textContent = `Backlog (>${{backlogDays}} days) (${{backlogCases.length.toLocaleString()}})`;
                  button.disabled = backlogCases.length === 0;
                }}
                button.setAttribute("aria-pressed", String(mode === chosenFilter));
              }});

              title.textContent = owner;
              summary.textContent =
                chosenFilter === "backlog"
                  ? `Showing ${{visible.length.toLocaleString()}} backlog case${{visible.length === 1 ? "" : "s"}} of ${{allOwnerCases.length.toLocaleString()}} open`
                  : `${{visible.length.toLocaleString()}} open case${{visible.length === 1 ? "" : "s"}} · ${{backlogCases.length.toLocaleString()}} in backlog`;
              drilldown.hidden = false;
              if (shouldScroll) scrollToElement(drilldown);
            }};

            if (select) {{
              select.addEventListener("change", () => {{
                if (!select.value) closeDrilldown(false);
                else renderDrilldown(select.value, "all", true);
              }});
            }}

            if (plot && typeof plot.on === "function") {{
              plot.on("plotly_click", (event) => {{
                const point = event.points && event.points[0];
                const owner = point && point.customdata && point.customdata[0];
                if (!owner) return;
                if (selectedOwner === String(owner)) closeDrilldown(false);
                else renderDrilldown(String(owner), "all", true);
              }});
            }}

            filterButtons.forEach((button) => {{
              button.addEventListener("click", () => {{
                if (!selectedOwner || button.disabled) return;
                renderDrilldown(selectedOwner, button.dataset.staffFilter, false);
              }});
            }});

            if (clearButton) {{
              clearButton.addEventListener("click", () => closeDrilldown(true));
            }}
          }})();
        </script>
      </div>
    """


_OBSERVATION_SORT_SPECS: dict[str, tuple[str, str, str]] = {
    "record_id": ("record-id", "text", ""),
    "item_label": ("item-label", "text", ""),
    "age_days": ("age-days", "number", "numeric-col"),
    "idle_days": ("idle-days", "number", "numeric-col"),
    "step_name": ("step-name", "text", ""),
    "status": ("status", "text", ""),
    "owner": ("owner", "text", ""),
    "submitted_at": ("submitted-at", "number", ""),
    "last_activity_at": ("last-activity-at", "number", ""),
}


def _observation_cell(column: str, value: object) -> str:
    if column == "owner":
        return html.escape(observation_value(column, value))
    if pd.isna(value) or str(value) == "":
        return ""
    if column == "exception_reasons":
        parts = [part.strip() for part in str(value).split("; ") if part.strip()]
        if not parts:
            return ""
        tags = "".join(
            f'<span class="observation-reason-tag" data-reason-kind="{observation_reason_kind(part)}">'
            f"{html.escape(format_reason_label(part))}</span>"
            for part in parts
        )
        return f'<div class="observation-reason-list">{tags}</div>'
    label = html.escape(observation_value(column, value))
    if column == "step_name":
        role = _workflow_step_role(value)
        return (
            f'<span class="observation-step">'
            f'<span class="role-dot" data-role="{role}" aria-hidden="true"></span>'
            f"<span>{label}</span></span>"
        )
    if column != "status":
        return label
    kind = {
        "inprogress": "progress",
        "needsreview": "review",
        "completed": "completed",
    }.get("".join(str(value).casefold().split()), "unknown")
    return f'<span class="observation-status status-{kind}">{label}</span>'


def _table_html(
    exceptions: pd.DataFrame,
    *,
    context: content.PresentationContext | None = None,
    owner_display_names: dict[str, str] | None = None,
) -> str:
    presentation = (
        context
        or exceptions.attrs.get("presentation")
        or content.PresentationContext()
    )
    owner_names = (
        owner_display_names
        if owner_display_names is not None
        else exceptions.attrs.get("submitter_display_names")
    )
    if owner_names is None:
        owner_names = submitter_display_map(exceptions)
    columns = (
        "record_id",
        "item_label",
        "exception_reasons",
        "age_days",
        "idle_days",
        "step_name",
        "status",
        "owner",
        "submitted_at",
        "last_activity_at",
    )
    if exceptions.empty:
        return (
            '<div class="empty-table">'
            f"{html.escape(content.OBSERVATION_TABLE.empty_message)}</div>"
        )
    table = exceptions[
        [column for column in columns if column in exceptions.columns]
    ].copy()
    if "age_days" in table.columns:
        table["_age_sort"] = pd.to_numeric(table["age_days"], errors="coerce")
        table = table.sort_values(
            "_age_sort",
            ascending=False,
            na_position="last",
            kind="stable",
        ).drop(columns="_age_sort")

    raw_numeric: dict[str, list[float | None]] = {}
    for duration_col in ("age_days", "idle_days"):
        if duration_col in table.columns:
            numeric_series = pd.to_numeric(table[duration_col], errors="coerce")
            raw_numeric[duration_col] = [
                None if pd.isna(v) else float(v) for v in numeric_series.tolist()
            ]
            table[duration_col] = [
                format_one_decimal(v, suffix=" days", missing="—")
                for v in raw_numeric[duration_col]
            ]

    raw_timestamps: dict[str, list[str]] = {}
    for date_col in ("submitted_at", "last_activity_at"):
        if date_col in table.columns:
            ts_series = dashboard_time_series(table[date_col])
            raw_timestamps[date_col] = [
                "" if pd.isna(ts) else str(int(ts.value // 1_000_000))
                for ts in ts_series.tolist()
            ]
            table[date_col] = ts_series.dt.strftime("%Y-%m-%d %I:%M %p %Z").fillna("")

    sort_icon = (
        '<svg class="table-sort-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false">'
        '<path class="sort-up" d="M5 6.5 8 3.5 11 6.5"/>'
        '<path class="sort-down" d="M5 9.5 8 12.5 11 9.5"/>'
        "</svg>"
    )
    header_parts = []
    for column in table.columns:
        label = html.escape(
            content.OBSERVATION_TABLE.header_labels.get(
                column, column.replace("_", " ").title()
            )
        )
        spec = _OBSERVATION_SORT_SPECS.get(column)
        if spec:
            sort_key, sort_type, col_class = spec
            class_attr = f' class="{col_class}"' if col_class else ""
            aria_sort = "descending" if column == "age_days" else "none"
            header_parts.append(
                f'<th scope="col" data-field="{column}"{class_attr} aria-sort="{aria_sort}">'
                f'<button type="button" class="table-sort-button" '
                f'data-sort-key="{sort_key}" data-sort-type="{sort_type}">'
                f"<span>{label}</span>{sort_icon}</button></th>"
            )
        else:
            header_parts.append(f'<th scope="col" data-field="{column}">{label}</th>')
    headers = "".join(header_parts)

    thresholds = {
        "age_days": float(presentation.old_age_days),
        "idle_days": float(presentation.stale_idle_days),
    }

    rows = []
    table_columns = list(table.columns)
    col_lists = {col: table[col].tolist() for col in table_columns}
    row_count = len(table)
    age_num_list = raw_numeric.get("age_days")
    idle_num_list = raw_numeric.get("idle_days")
    sub_ts_list = raw_timestamps.get("submitted_at")
    act_ts_list = raw_timestamps.get("last_activity_at")
    record_id_list = col_lists.get("record_id")
    reasons_col = col_lists.get("exception_reasons")
    step_col = col_lists.get("step_name")
    status_col = col_lists.get("status")
    owner_col = col_lists.get("owner")
    item_label_col = col_lists.get("item_label")

    for row_idx in range(row_count):
        cell_parts = []
        for column in table_columns:
            value = col_lists[column][row_idx]
            classes: list[str] = []
            if column in ("age_days", "idle_days"):
                classes.append("numeric-cell")
                num_val = raw_numeric[column][row_idx]
                if num_val is None:
                    classes.append("is-missing")
                elif num_val >= thresholds[column] or num_val < 0:
                    classes.append("is-flagged")
                cell_html = html.escape(str(value))
            elif column in ("submitted_at", "last_activity_at"):
                if str(value) == "":
                    classes.append("is-missing")
                    cell_html = "—"
                else:
                    cell_html = html.escape(str(value))
            elif column == "owner":
                display_owner = observation_value(
                    column, value, owner_display_names=owner_names
                )
                if display_owner == content.MISSING_SUBMITTER:
                    classes.append("is-missing")
                cell_html = html.escape(display_owner)
            else:
                cell_html = _observation_cell(column, value)
            class_attr = f' class="{" ".join(classes)}"' if classes else ""
            cell_parts.append(f'<td data-field="{column}"{class_attr}>{cell_html}</td>')

        package_raw = record_id_list[row_idx] if record_id_list is not None else ""
        package_text = "" if pd.isna(package_raw) else str(package_raw)
        package_id = html.escape(package_text, quote=True)
        raw_reasons = reasons_col[row_idx] if reasons_col is not None else ""
        reason_list = (
            []
            if pd.isna(raw_reasons) or not str(raw_reasons).strip()
            else [part.strip() for part in str(raw_reasons).split("; ") if part.strip()]
        )
        reasons = html.escape(json.dumps(reason_list), quote=True)
        step_val = observation_value("step_name", step_col[row_idx] if step_col is not None else None)
        status_val = observation_value("status", status_col[row_idx] if status_col is not None else None)
        owner_val = observation_value(
            "owner",
            owner_col[row_idx] if owner_col is not None else None,
            owner_display_names=owner_names,
        )
        step_esc = html.escape(step_val, quote=True)
        status_esc = html.escape(status_val, quote=True)
        owner_esc = html.escape(owner_val, quote=True)
        filter_attrs = (
            f'data-step_name="{step_esc}" data-status="{status_esc}" data-owner="{owner_esc}"'
        )
        item_label_text = observation_value(
            "item_label", item_label_col[row_idx] if item_label_col is not None else None
        )
        item_label = html.escape(item_label_text, quote=True)

        age_num = age_num_list[row_idx] if age_num_list is not None else None
        idle_num = idle_num_list[row_idx] if idle_num_list is not None else None
        sort_attrs = (
            f'data-sort-record-id="{package_id}" '
            f'data-sort-item-label="{item_label}" '
            f'data-sort-age-days="{"" if age_num is None else f"{age_num:.6f}"}" '
            f'data-sort-idle-days="{"" if idle_num is None else f"{idle_num:.6f}"}" '
            f'data-sort-step-name="{step_esc}" '
            f'data-sort-status="{status_esc}" '
            f'data-sort-owner="{owner_esc}" '
            f'data-sort-submitted-at="{sub_ts_list[row_idx] if sub_ts_list is not None else ""}" '
            f'data-sort-last-activity-at="{act_ts_list[row_idx] if act_ts_list is not None else ""}"'
        )
        rows.append(
            f'<tr data-package-id="{package_id}" data-item-label="{item_label}" '
            f'data-reasons="{reasons}" {filter_attrs} {sort_attrs}>'
            f'{"".join(cell_parts)}</tr>'
        )
    colgroup = "".join(f'<col data-field="{column}">' for column in table.columns)
    return (
        '<table class="data-table observation-table">'
        f"<colgroup>{colgroup}</colgroup><thead><tr>{headers}</tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table>'
    )


def _content_security_policy(markup: str) -> str:
    scripts = re.findall(
        r"<script\b[^>]*>(.*?)</script(?=[\t\n\f\r />])[^>]*>",
        markup,
        re.DOTALL | re.IGNORECASE,
    )
    # Browsers normalize line endings before checking inline script hashes.
    hashes = [
        "'sha256-"
        + base64.b64encode(
            hashlib.sha256(
                script.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
            ).digest()
        ).decode("ascii")
        + "'"
        for script in scripts
    ]
    return (
        "default-src 'none'; script-src "
        + " ".join(hashes)
        + "; style-src 'unsafe-inline'; img-src data: blob:; "
        "object-src 'none'; base-uri 'none'; form-action 'none'"
    )


def render_dashboard(
    *,
    df: pd.DataFrame,
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
    owner_history: pd.DataFrame,
    output_path: Path,
) -> Path:
    """Render a standalone offline HTML dashboard."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    generated = _format_generated_at(analytics.generated_at)
    divs, trend_controls = _plot_components(analytics, history, df=df)
    matrix_card = _age_idle_action_matrix_card(
        divs["age_idle_action_matrix"], analytics.chart_tables["age_idle_action_matrix"]
    )
    evaluation_type_card = _evaluation_type_card(analytics)
    staff_volume_card = _staff_volume_card(
        divs["submitted_by_workload"], analytics, df
    )
    print_script = export_script(_json_for_script)
    # Hash known script fragments before any report tables are rendered.
    policy = html.escape(
        _content_security_policy(
            "".join(divs.values())
            + matrix_card
            + evaluation_type_card
            + staff_volume_card
            + TOOLTIP_SCRIPT
            + NAVIGATION_SCRIPT
            + CATEGORY_SCRIPT
            + TREND_SCRIPT
            + DATA_SCRIPT
            + RESPONSIVE_SCRIPT
            + OBSERVATION_SCRIPT
            + print_script
        ),
        quote=True,
    )
    shown_exceptions = len(analytics.exceptions)
    page_copy = content.PAGE
    sections = content.SECTION_CONTENT
    evaluation_table_copy = content.EVALUATION_TYPE_TABLE
    observation_copy = content.OBSERVATION_TABLE
    intro_html = '<p class="header-intro">A clear snapshot of transfer credit workload, progress, and cases to review.</p>'
    table_summary = observation_copy.summary_template.format(
        shown=shown_exceptions,
        total=len(analytics.exceptions),
    )
    main_tabs = tab_bar(
        "sections",
        "Dashboard sections",
        (
            ("overview-panel", "Dashboard Overview"),
            ("operations-panel", sections["operations"].title),
            ("risk-panel", sections["risk"].title),
            ("evaluation-types-panel", "Evaluation Types"),
            ("trends-panel", "Trends"),
            ("staff-panel", "Submission Activity"),
            ("exceptions-panel", "Observations"),
        ),
    )
    workload_tabs = tab_bar(
        "operations",
        sections["operations"].title,
        (
            ("case-metrics-panel", "Case breakdown"),
            ("aging-panel", "Case aging"),
        ),
    )
    trends_tabs = tab_bar(
        "trends",
        sections["trends"].title,
        (
            ("trends-completions-panel", "Completions"),
            ("trends-history-panel", "Backlog & aging"),
        ),
    )
    recent_closures_pill = _recent_closures_count_pill(
        analytics.chart_tables["daily_closures"],
        analytics.generated_at,
    )
    open_step_labels = (
        analytics.chart_tables["in_the_works_by_step"]["step_name"].tolist()
        if "step_name" in analytics.chart_tables["in_the_works_by_step"].columns
        else []
    )
    aging_step_labels = (
        analytics.chart_tables["aging_by_step"]["step_name"].tolist()
        if "step_name" in analytics.chart_tables["aging_by_step"].columns
        else []
    )
    status_total_count = int(
        pd.to_numeric(
            analytics.chart_tables["status_mix"].get("count", pd.Series(dtype=float)),
            errors="coerce",
        )
        .fillna(0)
        .sum()
    )
    open_step_total = int(
        pd.to_numeric(
            analytics.chart_tables["in_the_works_by_step"].get(
                "count", pd.Series(dtype=float)
            ),
            errors="coerce",
        )
        .fillna(0)
        .sum()
    )
    submitter_open_total = int(
        pd.to_numeric(
            analytics.chart_tables["owner_workload"].get(
                "count", pd.Series(dtype=float)
            ),
            errors="coerce",
        )
        .fillna(0)
        .sum()
    )
    open_role_legend = _role_legend_html(open_step_labels)
    aging_role_legend = _role_legend_html(aging_step_labels)
    total_report_cases = int(analytics.snapshot_metrics.get("total_records", 0))
    dated_submissions = int(
        pd.to_numeric(
            analytics.chart_tables["submitted_by_date_activity"].get(
                "count", pd.Series(dtype=float)
            ),
            errors="coerce",
        )
        .fillna(0)
        .sum()
    )
    excluded_dated = max(0, total_report_cases - dated_submissions)
    staff_date_exclusion_html = (
        '<p class="action-matrix-coverage">'
        f"{excluded_dated:,} {'case' if excluded_dated == 1 else 'cases'} "
        "excluded for missing or invalid submission dates</p>"
        if excluded_dated
        else ""
    )
    staff_date_card = _chart_card(
        divs["submitted_by_date_activity"],
        "submitted_by_date_activity",
        help_id="submitted-by-date-help",
        extra_class="chart-container-wide",
        header_controls=trend_controls.get("submitted_by_date_activity", ""),
        lead_html=staff_date_exclusion_html,
        context=analytics.presentation,
    )
    submitter_display_names = _canonical_submitter_map(analytics, df)
    exceptions_table_df = analytics.exceptions.copy(deep=False)
    exceptions_table_df.attrs = {
        **analytics.exceptions.attrs,
        "presentation": analytics.presentation,
        "submitter_display_names": submitter_display_names,
    }
    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="{policy}">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(analytics.dashboard_title)}</title>
  <style>
{theme.STYLESHEET}
  </style>
</head>
<body id="dashboard-top">
  <header class="university-masthead">
    <span class="university-name">UMass Lowell</span>
    <span class="university-team">Office of the Registrar · Transfer Credit Team</span>
  </header>
  <main class="dashboard-shell">
    <div class="dashboard-tabs" id="dashboard-tabs">
    <aside class="dashboard-sidebar" aria-label="Report navigation">
      <button type="button" id="toggle-report-navigation" class="guide-button" aria-controls="sections-tabs report-utilities" aria-expanded="true" hidden>Sections: <span id="current-report-section">Dashboard Overview</span></button>
      {main_tabs}
      <div class="sidebar-utilities" id="report-utilities">
        <div class="pdf-export">
          <p class="pdf-export-status" id="pdf-export-status" role="status" aria-live="polite"></p>
          <div class="pdf-export-control">
            <button type="button" id="save-pdf" aria-describedby="pdf-export-hint">
              <svg class="pdf-printer-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M6 9V3h12v6M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/>
                <rect x="6" y="14" width="12" height="7" rx="1"/><path d="M18 12h.01"/>
              </svg>
              <span class="pdf-spinner" aria-hidden="true"></span>
              <span class="pdf-button-label">{html.escape(page_copy.save_pdf)}</span>
            </button>
            <span id="pdf-export-hint" class="pdf-export-hint" role="tooltip">{html.escape(page_copy.save_pdf_hint)}</span>
          </div>
        </div>
        <button type="button" class="guide-button" id="show-workflow-guide"
                aria-haspopup="dialog" aria-controls="workflow-guide">
          <svg class="guide-trigger-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>
          </svg>
          <span>Process guide</span>
        </button>
        <p class="authorship-credit"><span>{html.escape(page_copy.authorship_prefix)} </span><strong>{html.escape(page_copy.author_name)}</strong></p>
        <p class="sidebar-generated-at">{html.escape(page_copy.generated_prefix)} {html.escape(generated)}</p>
      </div>
    </aside>
    <div id="overview-panel" data-tab-panel="sections" aria-labelledby="overview-title">
    <header class="dashboard-header">
      <div class="header-top">
        <span class="eyebrow">{html.escape(page_copy.team_eyebrow)}</span>
        <p class="authorship-credit print-credit"><span>{html.escape(page_copy.authorship_prefix)} </span><strong>{html.escape(page_copy.author_name)}</strong></p>
      </div>
      <h1>{html.escape(analytics.dashboard_title)}</h1>
      {intro_html}
    </header>

    <section class="dashboard-section" aria-labelledby="overview-title">
      <div class="section-heading">
        {_eyebrow_html(sections["overview"].eyebrow)}
        <h2 class="section-title" id="overview-title">{html.escape(sections["overview"].title)}</h2>
      </div>
      {_kpi_html(analytics)}
      <div class="overview-charts">
        <article class="chart-container" aria-label="Open cases by workflow step"><div class="card-heading"><h2>Open cases by workflow step</h2><a class="overview-link" href="#case-metrics-panel">Explore workload →</a></div>{open_role_legend}{divs["overview_steps"]}</article>
        {_chart_card(divs["overview_completions"], "recent_closures", help_id="overview-completions-help", header_link='<a class="overview-link" href="#trends-panel">Explore trends →</a>', show_completion_note=True, context=analytics.presentation)}
        {_overview_actions_html(analytics)}
      </div>
    </section>
    </div>

    <section class="dashboard-section" id="operations-panel" data-tab-panel="sections" aria-labelledby="operations-title">
      <div class="section-heading">
        {_eyebrow_html(sections["operations"].eyebrow)}
        <h2 class="section-title" id="operations-title">{html.escape(sections["operations"].title)}</h2>
        <p class="section-copy">{html.escape(sections["operations"].description or "")}</p>
      </div>
      {workload_tabs}
      <div id="case-metrics-panel" data-tab-panel="operations">
      <div class="case-metrics-grid">
        {_chart_card(divs["status_mix"], "status_mix", help_id="status-mix-help", extra_class="status-mix-card", count_pill=_count_pill_text(status_total_count, "total case", "total cases"), context=analytics.presentation)}
        {_chart_card(divs["in_the_works_by_step"], "in_the_works_by_step", help_id="in-the-works-by-step-help", count_pill=_count_pill_text(open_step_total, "open case", "open cases"), lead_html=open_role_legend, context=analytics.presentation)}
        {_chart_card(divs["owner_workload"], "owner_workload", help_id="owner-workload-help", count_pill=_count_pill_text(submitter_open_total, "open case", "open cases"), context=analytics.presentation)}
      </div>
      </div>
      <div id="aging-panel" data-tab-panel="operations">
      <div class="aging-grid">
        {_chart_card(divs["aging_by_step"], "aging_by_step", help_id="aging-by-step-help", count_pill=_aging_count_pill(analytics.chart_tables["aging_by_step"]), lead_html=aging_role_legend, context=analytics.presentation)}
        {_chart_card(divs["workflow_aging_matrix"], "workflow_aging_matrix", help_id="workflow-aging-matrix-help", extra_class="chart-container-wide", count_pill=_matrix_count_pill(analytics.chart_tables["workflow_aging_matrix"]), lead_html=f'<p class="action-matrix-coverage">Strict backlog (&gt;{analytics.presentation.backlog_age_days:g} days): {analytics.snapshot_metrics["backlog_count"]:,}</p>', context=analytics.presentation)}
      </div>
      </div>
    </section>

    <section class="dashboard-section" id="risk-panel" data-tab-panel="sections" aria-labelledby="risk-title">
      <div class="section-heading">
        {_eyebrow_html(sections["risk"].eyebrow)}
        <h2 class="section-title" id="risk-title">{html.escape(sections["risk"].title)}</h2>
        <p class="section-copy">{html.escape(sections["risk"].description or "")}</p>
      </div>
      <div class="risk-grid">
        {matrix_card}
      </div>
    </section>

    <section class="dashboard-section" id="evaluation-types-panel" data-tab-panel="sections" aria-labelledby="evaluation-types-title">
      <div class="section-heading">
        {_eyebrow_html(sections["evaluation_types"].eyebrow)}
        <h2 class="section-title" id="evaluation-types-title">{html.escape(sections["evaluation_types"].title)}</h2>
        <p class="section-copy">{html.escape(sections["evaluation_types"].description or "")}</p>
      </div>
      {evaluation_type_card}
    </section>

    <section class="dashboard-section" id="trends-panel" data-tab-panel="sections" aria-labelledby="trends-title">
      <div class="section-heading">
        {_eyebrow_html(sections["trends"].eyebrow)}
        <h2 class="section-title" id="trends-title">{html.escape(sections["trends"].title)}</h2>
        <p class="section-copy">{html.escape(sections["trends"].description or "")}</p>
      </div>
      {trends_tabs}
      <div id="trends-completions-panel" data-tab-panel="trends">
        <p class="section-copy completion-date-note trends-subtab-note">{html.escape(_completion_note_text(analytics.presentation))}</p>
        <div class="trend-completions-grid">
          {_chart_card(divs["daily_closures"], "daily_closures", help_id="daily-closures-help", extra_class="trend-hero-card", header_controls=trend_controls.get("daily_closures", ""), context=analytics.presentation)}
          {_chart_card(divs["closed_by_month"], "closed_by_month", help_id="closed-by-month-help", header_controls=trend_controls.get("closed_by_month", ""), context=analytics.presentation)}
          {_chart_card(divs["recent_closures"], "recent_closures", help_id="recent-closures-help", count_pill=recent_closures_pill, context=analytics.presentation)}
        </div>
      </div>
      <div id="trends-history-panel" data-tab-panel="trends">
        <div class="trend-history-grid">
          {_chart_card(divs["backlog_trend"], "backlog_trend", help_id="backlog-trend-help", header_controls=trend_controls.get("backlog_trend", ""), context=analytics.presentation)}
          {_chart_card(divs["age_trend"], "age_trend", help_id="age-trend-help", header_controls=trend_controls.get("age_trend", ""), context=analytics.presentation)}
        </div>
      </div>
    </section>

    <section class="dashboard-section" id="staff-panel" data-tab-panel="sections" aria-labelledby="staff-title">
      <div class="section-heading">
        {_eyebrow_html(sections["staff"].eyebrow)}
        <h2 class="section-title" id="staff-title">{html.escape(sections["staff"].title)}</h2>
        <p class="section-copy">{html.escape(sections["staff"].description or "")}</p>
      </div>
      <div class="staff-metric-note" role="note" aria-label="Submission activity metric scope">
        <svg class="staff-metric-note-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <circle cx="12" cy="12" r="9"/><path d="M12 16v-4m0-4h.01"/>
        </svg>
        <p>{html.escape(content.SUBMISSION_ACTIVITY_NOTE)}</p>
      </div>
      <div class="staff-grid">
        {staff_volume_card}
        {staff_date_card}
      </div>
    </section>

    <section class="dashboard-section" id="exceptions-panel" data-tab-panel="sections" aria-labelledby="exceptions-title">
      <div class="section-heading">
        {_eyebrow_html(sections["exceptions"].eyebrow)}
        <h2 class="section-title" id="exceptions-title">{html.escape(sections["exceptions"].title)}</h2>
        <p class="section-copy">{html.escape(sections["exceptions"].description or "")}</p>
      </div>
      <div class="table-container" id="problem-rows-table">
        <div class="table-card-header">
          <div class="card-heading">
            <h2>{html.escape(observation_copy.title)}</h2>
            {_help_control(observation_copy.title, observation_copy.help_text, help_id="problem-rows-table-help")}
            <span class="card-count-pill">{html.escape(_count_pill_text(shown_exceptions, "case", "cases"))}</span>
          </div>
        </div>
        {observation_controls(analytics.exceptions, owner_display_names=submitter_display_names)}
        <div class="table-scroll" tabindex="0" role="region" aria-label="Case observations; scroll to view all columns">{_table_html(exceptions_table_df)}</div>
        <div class="table-card-footer">
          <span class="table-summary" role="status" aria-live="polite">{html.escape(table_summary)}</span>
          <span class="print-table-summary">{html.escape(table_summary)}</span>
        </div>
      </div>
    </section>
    <footer class="page-footer">
      <a class="jump-to-top" href="#dashboard-top">{html.escape(page_copy.jump_to_top)}</a>
    </footer>
    </div>
    {_process_guide_html(analytics.presentation)}
  </main>
  {TOOLTIP_SCRIPT}
  {NAVIGATION_SCRIPT}
  {CATEGORY_SCRIPT}
  {TREND_SCRIPT}
  {DATA_SCRIPT}
  {RESPONSIVE_SCRIPT}
  {OBSERVATION_SCRIPT}
  {print_script}
</body>
</html>
"""
    output_path.write_text(html_text, encoding="utf-8", newline="\n")
    return output_path
