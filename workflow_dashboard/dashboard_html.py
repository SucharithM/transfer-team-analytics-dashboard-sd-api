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
from .dashboard_observations import OBSERVATION_SCRIPT, observation_controls, observation_value
from .analytics import (
    AGING_BAND_LABELS,
    AnalyticsBundle,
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


def _line_chart(
    history: pd.DataFrame,
    metric: str,
    title: str,
    y_title: str,
    *,
    one_decimal: bool = False,
    coverage_columns: tuple[str, str] | None = None,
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
    fig = go.Figure(
        go.Scatter(
            x=local_run_times.dt.tz_localize(None).dt.normalize(),
            y=history[metric],
            mode="lines+markers",
            connectgaps=False,
            line=dict(color=PRIMARY, width=theme.number("chart-line-width")),
            marker=dict(size=theme.number("chart-line-point-size")),
            customdata=customdata,
            hovertemplate=hovertemplate,
        )
    )
    _base_layout(fig, title, height=theme.number("chart-height-line"))
    if empty_message:
        fig.update_layout(meta={'empty_message': empty_message})
        fig.add_annotation(text=empty_message, x=.5, y=.5, xref='paper', yref='paper', showarrow=False, font=dict(color=MUTED))
    fig.update_layout(margin=theme.margin("chart-margin-line"))
    fig.update_xaxes(
        title=content.CHART_LABELS.date,
        tickformat="%b %-d\n%Y" if local_run_times.dt.year.nunique() > 1 else "%b %-d",
        dtick=86400000 if (local_run_times.max() - local_run_times.min()).days <= 7 else None,
    )
    if len(history) == 1:
        day = local_run_times.dt.tz_localize(None).dt.normalize().iloc[0]
        fig.update_xaxes(
            range=[day - pd.Timedelta(days=1), day + pd.Timedelta(days=1)],
            tickvals=[day],
            tickformat="%b %-d",
        )
    fig.update_yaxes(title=y_title, rangemode="tozero")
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
            marker=dict(color=PRIMARY),
            hovertemplate=(
                content.CHART_LABELS.close_date
                + ": %{x|%Y-%m-%d}<br>"
                + content.CHART_LABELS.cases_closed
                + ": %{y}<extra></extra>"
            ),
        )
    )
    rolling = table.dropna(subset=["rolling_7_day_avg"])
    fig.add_trace(
        go.Scatter(
            x=rolling["closed_date"],
            y=rolling["rolling_7_day_avg"],
            name=content.CHART_LABELS.seven_day_average,
            mode="lines+markers",
            line=dict(color=PRIMARY_DARK, dash="dot", width=theme.number("chart-line-width")),
            marker=dict(size=theme.number("chart-completion-point-size")),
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
    _base_layout(fig, title, height=theme.number("chart-height-heatmap"))
    fig.update_layout(
        margin=theme.margin("chart-margin-completion"),
        bargap=theme.number("chart-bar-gap"),
        legend=dict(y=1.08, yanchor="bottom"),
    )
    fig.update_xaxes(title=content.CHART_LABELS.close_date)
    fig.update_yaxes(
        title=content.CHART_LABELS.cases_closed,
        rangemode="tozero",
    )
    return fig


def _recent_closures_chart(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
    *,
    height: float | None = None,
) -> go.Figure:
    """Plot closure counts for the seven most recent completed Eastern days."""

    chart_copy = content.CHART_CONTENT["recent_closures"]
    required_columns = {"closed_date", "closed_count"}
    if not required_columns.issubset(table.columns):
        return _empty_figure(chart_copy.title)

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
                + ": %{y}<extra></extra>"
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
    fig.update_yaxes(
        title=content.CHART_LABELS.cases_closed,
        rangemode="tozero",
        nticks=8,
        dtick=1 if max_count < 8 else None,
        showgrid=True,
        zeroline=True,
        zerolinecolor=theme.value("chart-baseline"),
        showline=False,
    )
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
    hovertemplate = (
        content.CHART_LABELS.close_month
        + ": %{x|%b %Y}<br>"
        + content.CHART_LABELS.closed_cases
        + ": %{y}<br>"
        + content.CHART_LABELS.median_completion
        + ": %{customdata[0]}<br>"
        + content.CHART_LABELS.completion_coverage
        + ": %{customdata[1]}<extra></extra>"
    )
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=table["closed_month_start"],
            y=table["closed_count"],
            name=content.CHART_LABELS.closed_cases,
            marker=dict(color=PRIMARY),
            text=table["closed_count"].astype(str),
            textposition="outside",
            cliponaxis=False,
            customdata=list(zip(median_days, coverage_labels)),
            hovertemplate=hovertemplate,
        )
    )
    _base_layout(fig, title, height=theme.number("chart-height-daily"))
    fig.update_layout(
        margin=theme.margin("chart-margin-monthly"),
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
    )
    fig.update_yaxes(
        title=content.CHART_LABELS.closed_cases,
        rangemode="tozero",
    )
    return fig


def _submitted_by_date_heatmap(table: pd.DataFrame) -> go.Figure:
    title = content.CHART_CONTENT["submitted_by_date_activity"].title
    if table.empty:
        return _empty_figure(title)
    pivot = table.pivot_table(
        index="owner",
        columns="submitted_date",
        values="count",
        aggfunc="sum",
        fill_value=0,
    )
    if pivot.empty:
        return _empty_figure(title)
    pivot = pivot.loc[pivot.sum(axis=1).sort_values(ascending=False).index]
    fig = go.Figure(
        go.Heatmap(
            z=pivot.values,
            x=[str(value) for value in pivot.columns],
            y=[_wrap_label(value, 22) for value in pivot.index],
            colorscale=[[0, theme.value("primary-soft")], [1, PRIMARY]],
            hovertemplate=(
                content.CHART_LABELS.date
                + ": %{x}<br>"
                + content.CHART_LABELS.staff
                + ": %{y}<br>"
                + content.CHART_LABELS.submissions
                + ": %{z}<extra></extra>"
            ),
            colorbar=dict(title=content.CHART_LABELS.submissions),
        )
    )
    height = max(
        theme.number("chart-height-heatmap"),
        theme.number("chart-bar-height-base") + theme.number("chart-bar-row-height") * len(pivot),
    )
    _base_layout(fig, title, height=height)
    fig.update_xaxes(title=content.CHART_LABELS.submitted_date)
    fig.update_yaxes(title=content.CHART_LABELS.staff, automargin=True)
    return fig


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
            text=f"Within {backlog_age_days:g} days",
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
            text=f"Backlog (>{backlog_age_days:g} days)",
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


def _trend_views(fig: go.Figure, key: str) -> dict[str, go.Figure]:
    """Slice already calculated series, keeping rolling averages and hover data intact."""
    legend_space = theme.number("chart-trend-legend-space") if key == "daily_closures" and fig.data else 0
    margin = theme.margin("chart-margin-trend")
    margin["t"] += legend_space
    fig.update_layout(
        height=theme.number("chart-height-trend") + legend_space,
        margin={**margin, "autoexpand": key == "closed_by_month"},
    )
    views = {"all": fig}
    if key == "recent_closures" or not fig.data:
        return views
    years = sorted(
        {pd.Timestamp(date).year for trace in fig.data for date in trace.x}, reverse=True
    )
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
        view.update_xaxes(autorange=True, range=None)
        if key == 'age_trend':
            view.update_layout(annotations=[])
            if all(pd.isna(value) for value in view.data[0].y):
                view.add_annotation(text=(fig.layout.meta or {}).get('empty_message', content.COMMON.insufficient_data), x=.5, y=.5,
                    xref='paper', yref='paper', showarrow=False, font=dict(color=MUTED))
        if key == "closed_by_month":
            pairs = [
                (date, label)
                for date, label in zip(fig.layout.xaxis.tickvals, fig.layout.xaxis.ticktext)
                if pd.Timestamp(date).year == year
            ]
            view.update_xaxes(tickvals=[p[0] for p in pairs], ticktext=[p[1] for p in pairs])
        elif key in {"backlog_trend", "age_trend"}:
            view.update_xaxes(tickformat="%b %-d")
            dates = pd.DatetimeIndex(view.data[0].x)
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


def _trend_controls(
    views: dict[str, go.Figure], key: str,
    context: content.PresentationContext = content.PresentationContext(),
) -> str:
    years = [year for year in views if year != "all"]
    if not years:
        return ""
    title = html.escape(content.CHART_CONTENT[key].formatted(context).title)
    if len(years) == 1:
        return (
            '<div class="trend-year-controls"><span>Year</span>'
            f'<span class="trend-year-chip">{years[0]}</span></div>'
        )
    plot_id = f"plot-{key.replace('_', '-')}"
    buttons = "".join(
        f'<button type="button" class="trend-year-chip" data-trend-year="{year}" '
        f'aria-controls="{plot_id}" aria-pressed="{str(year == years[0]).lower()}">'
        f'{"All years" if year == "all" else year}</button>'
        for year in views
    )
    payload = _json_for_script(
        {year: json.loads(view.to_json()) for year, view in views.items()}
    )
    return (
        f'<div class="trend-year-controls" role="group" aria-label="Year for {title}">'
        f'<span>Year</span>{buttons}<span class="trend-year-status" role="status"></span></div>'
        f'<script type="application/json" id="{plot_id}-years">{payload}</script>'
    )


TREND_SCRIPT = """
<script>
(() => {
  const pending = new Set();
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-trend-year]');
    if (!button || button.getAttribute('aria-pressed') === 'true') return;
    const group = button.closest('.trend-year-controls');
    if (group.getAttribute('aria-busy') === 'true') return;
    const plot = document.getElementById(button.getAttribute('aria-controls'));
    const views = JSON.parse(document.getElementById(plot.id + '-years').textContent);
    const view = views[button.dataset.trendYear];
    group.setAttribute('aria-busy', 'true');
    plot.dataset.pdfReady = 'false';
    const update = Plotly.react(plot, view.data, view.layout, plot._context).then(() => {
      group.querySelectorAll('button').forEach(item =>
        item.setAttribute('aria-pressed', String(item === button)));
      group.querySelector('[role="status"]').textContent = '';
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


def _plot_divs(
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
) -> dict[str, str]:
    chart_content = {
        key: value.formatted(analytics.presentation)
        for key, value in content.CHART_CONTENT.items()
    }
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
            backlog_age_days=analytics.presentation.backlog_age_days,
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
        "submitted_by_workload": _bar_chart(
            analytics.chart_tables["submitted_by_workload"],
            "owner",
            "count",
            chart_content["submitted_by_workload"].title,
            content.CHART_LABELS.records,
            dynamic_height=True,
            color_dimension="staff",
            category_order=analytics.team_members,
        ),
        "submitted_by_date_activity": _submitted_by_date_heatmap(
            analytics.chart_tables["submitted_by_date_activity"]
        ),
        "backlog_trend": _line_chart(
            history,
            "backlog_count",
            chart_content["backlog_trend"].title,
            content.CHART_LABELS.backlog,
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
    data_history = _latest_daily_history(history)
    include_plotlyjs: bool | str = True
    for key, fig in figures.items():
        controls = ""
        if key in TREND_KEYS:
            views = _trend_views(fig, key)
            controls = _trend_controls(views, key, analytics.presentation)
            fig = list(views.values())[1] if len(views) > 1 else fig
        divs[key] = to_html(
            fig,
            include_plotlyjs=include_plotlyjs,
            full_html=False,
            div_id=f"plot-{key.replace('_', '-')}",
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
        if key in TREND_KEYS:
            divs[key] = controls + '<div class="trend-plot">' + divs[key] + '</div>'
        title = 'Open cases by workflow step' if key == 'overview_steps' else chart_content.get(key, chart_content['recent_closures']).title
        divs[key] += chart_data(key, title, analytics, data_history, fig)
        include_plotlyjs = False
    divs["status_mix"] = (
        _status_mix_visual(analytics.chart_tables["status_mix"])
        + chart_data("status_mix", chart_content["status_mix"].title, analytics, data_history)
    )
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
          <a class="overview-action" href="#problem-rows-table">
            <strong class="action-count">{len(analytics.exceptions):,}</strong>
            <span class="action-description">Cases with timing or data-quality observations
              <span class="action-link">Review all observations →</span>
            </span>
          </a>
        </div>
      </article>
    """


def _process_guide_html() -> str:
    legend = content.WORKFLOW_LEGEND
    items = "\n".join(f"""
        <div class="legend-item">
          <span class="legend-number">{index}.</span>
          <div>
            <h3>{html.escape(item.title)}</h3>
            <p>{html.escape(item.description)}</p>
          </div>
        </div>
        """ for index, item in enumerate(legend.items, start=1))
    return f"""
    <dialog class="workflow-guide" id="workflow-guide" aria-labelledby="workflow-legend-title">
        <div class="legend-heading">
          <div>
            <span class="eyebrow">{html.escape(legend.eyebrow)}</span>
            <h2 class="section-title" id="workflow-legend-title">{html.escape(legend.title)}</h2>
          </div>
          <button type="button" class="guide-button" id="close-workflow-guide" autofocus>Close</button>
        </div>
        <p class="section-copy">{html.escape(legend.description)}</p>
        <div class="legend-grid">{items}</div>
        <section class="report-about"><h3>About this report</h3>
          {"".join(f"<p>{html.escape(paragraph)}</p>" for paragraph in content.PAGE.intro_paragraphs)}
        </section>
    </dialog>
    """


def _chart_card(
    div: str,
    chart_key: content.ChartKey,
    *,
    help_id: str,
    extra_class: str = "",
    header_link: str = "",
    count_pill: str = "",
    lead_html: str = "",
    context: content.PresentationContext = content.PresentationContext(),
) -> str:
    chart_copy = content.CHART_CONTENT[chart_key].formatted(context)
    note = ""
    if chart_key in {"closed_by_month", "daily_closures", "recent_closures"}:
        note = (
            '<p class="section-copy completion-date-note">'
            f"{html.escape(content.COMPLETION_DATE_NOTE)}</p>"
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
    rows = [
        {
            "record_id": str(row["record_id"]),
            "item_label": observation_value("item_label", row.get("item_label")),
            "step_name": str(row["step_name"]),
            "age_days": float(row["age_days"]),
            "idle_days": float(row["idle_days"]),
            "age_label": format_one_decimal(row["age_days"]),
            "idle_label": format_one_decimal(row["idle_days"]),
            "last_activity_at": last_activity_label,
            "action_bucket": str(row["action_bucket"]),
        }
        for (_, row), last_activity_label in zip(table.iterrows(), last_activity_labels)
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

    display_columns = [
        "evaluation_type",
        "total_count",
        "in_progress_count",
        "completed_count",
        "completion_rate",
        "backlog_summary",
        "median_open_age_summary",
        "median_completion_summary",
    ]
    headers = "".join(
        ('<th scope="col">' f"{html.escape(table_copy.header_labels[column])}</th>")
        for column in display_columns
    )
    rows: list[str] = []
    for _, row in summary.iterrows():
        total_count = int(row["total_count"])
        in_progress_count = int(row["in_progress_count"])
        completed_count = int(row["completed_count"])
        backlog_count = int(row["backlog_count"])
        completion_rate = format_one_decimal(
            (
                float(row["completion_rate"]) * 100
                if pd.notna(row["completion_rate"])
                else None
            ),
            suffix="%",
            missing="—",
        )
        median_open_age = format_one_decimal(
            row["median_open_age_days"],
            suffix=" days",
            missing=content.COMMON.insufficient_data,
        )
        median_completion = format_one_decimal(
            row["median_completion_days"],
            suffix=" days",
            missing=content.COMMON.insufficient_data,
        )
        cells = [
            (
                '<th scope="row" class="evaluation-type-name">'
                f"{html.escape(str(row['evaluation_type']))}</th>"
            ),
            f'<td class="numeric-cell">{total_count:,}</td>',
            f'<td class="numeric-cell">{in_progress_count:,}</td>',
            f'<td class="numeric-cell">{completed_count:,}</td>',
            f'<td class="numeric-cell">{completion_rate}</td>',
            f'<td class="numeric-cell">{backlog_count:,}</td>',
            ('<td class="metric-cell">' f"<strong>{median_open_age}</strong><small>{int(row['open_age_valid_count'])}/{in_progress_count} valid</small></td>"),
            ('<td class="metric-cell">' f"<strong>{median_completion}</strong><small>{int(row['completion_valid_count'])}/{completed_count} valid</small></td>"),
        ]
        rows.append(f"<tr>{''.join(cells)}</tr>")
    return (
        '<table class="data-table evaluation-type-table">'
        f"<thead><tr>{headers}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _observation_cell(column: str, value: object) -> str:
    if column == "owner":
        return html.escape(observation_value(column, value))
    if pd.isna(value) or str(value) == "":
        return ""
    label = html.escape(observation_value(column, value))
    if column == "step_name":
        return (
            f'<span class="observation-chip workflow-chip"><span>{label}</span></span>'
        )
    if column != "status":
        return label
    status = {
        "inprogress": (
            "progress",
            '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
        ),
        "needsreview": (
            "review",
            '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v1"/>',
        ),
        "completed": (
            "completed",
            '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
        ),
    }.get("".join(str(value).casefold().split()))
    kind, drawing = status if status else ("unknown", "")
    icon = (
        f'<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">{drawing}</svg>'
        if drawing
        else ""
    )
    return f'<span class="observation-chip status-{kind}">{icon}<span>{label}</span></span>'


def _table_html(exceptions: pd.DataFrame) -> str:
    columns = (
        "record_id",
        "item_label",
        "exception_reasons",
        "step_name",
        "status",
        "owner",
        "age_days",
        "idle_days",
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
    for date_col in ("submitted_at", "last_activity_at"):
        if date_col in table.columns:
            table[date_col] = (
                dashboard_time_series(table[date_col])
                .dt.strftime("%Y-%m-%d %I:%M %p %Z")
                .fillna("")
            )
    for duration_col in ("age_days", "idle_days"):
        if duration_col in table.columns:
            table[duration_col] = table[duration_col].map(
                lambda value: format_one_decimal(value, missing="")
            )
    headers = "".join(
        f'<th scope="col" data-field="{column}">{html.escape(content.OBSERVATION_TABLE.header_labels.get(column, column.replace("_", " ").title()))}</th>'
        for column in table.columns
    )
    rows = []
    for _, row in table.iterrows():
        cells = "".join(
            f'<td data-field="{column}">{_observation_cell(column, value)}</td>'
            for column, value in row.items()
        )
        package_id = html.escape(str(row.get('record_id', '')), quote=True)
        reasons = html.escape(json.dumps(str(row.get('exception_reasons', '')).split('; ')), quote=True)
        attributes = ' '.join(f'data-{field}="{html.escape(observation_value(field, row.get(field)), quote=True)}"' for field in ('step_name', 'status', 'owner'))
        item_label = html.escape(observation_value('item_label', row.get('item_label')), quote=True)
        rows.append(f'<tr data-package-id="{package_id}" data-item-label="{item_label}" data-reasons="{reasons}" {attributes}>{cells}</tr>')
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
    divs = _plot_divs(analytics, history)
    matrix_card = _age_idle_action_matrix_card(
        divs["age_idle_action_matrix"], analytics.chart_tables["age_idle_action_matrix"]
    )
    print_script = export_script(_json_for_script)
    # Hash known script fragments before any report tables are rendered.
    policy = html.escape(
        _content_security_policy(
            "".join(divs.values())
            + matrix_card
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
    staff_tabs = tab_bar(
        "staff",
        sections["staff"].title,
        (
            (
                "staff-volume-panel",
                content.CHART_CONTENT["submitted_by_workload"].title,
            ),
            (
                "staff-date-panel",
                content.CHART_CONTENT["submitted_by_date_activity"].title,
            ),
        ),
    )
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
                aria-haspopup="dialog" aria-controls="workflow-guide">Process guide</button>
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
        {_chart_card(divs["overview_completions"], "recent_closures", help_id="overview-completions-help", header_link='<a class="overview-link" href="#trends-panel">Explore trends →</a>', context=analytics.presentation)}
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
        {_chart_card(divs["workflow_aging_matrix"], "workflow_aging_matrix", help_id="workflow-aging-matrix-help", extra_class="chart-container-wide", count_pill=_matrix_count_pill(analytics.chart_tables["workflow_aging_matrix"]), context=analytics.presentation)}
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
        <span class="eyebrow">{html.escape(sections["evaluation_types"].eyebrow)}</span>
        <h2 class="section-title" id="evaluation-types-title">{html.escape(sections["evaluation_types"].title)}</h2>
        <p class="section-copy">{html.escape(sections["evaluation_types"].description or "")}</p>
      </div>
      <div class="table-container evaluation-type-table-container" id="evaluation-type-summary-table" role="region" aria-label="{html.escape(evaluation_table_copy.title)}">
        <div class="table-card-header">
          <div class="card-heading">
            <h2>{html.escape(evaluation_table_copy.title)}</h2>
            {_help_control(evaluation_table_copy.title, analytics.presentation.format(evaluation_table_copy.help_text), help_id="evaluation-type-summary-table-help")}
          </div>
        </div>
        <div class="table-scroll">
          {_evaluation_type_summary_html(analytics.chart_tables["evaluation_type_summary"])}
        </div>
      </div>
    </section>

    <section class="dashboard-section" id="trends-panel" data-tab-panel="sections" aria-labelledby="trends-title">
      <div class="section-heading">
        <span class="eyebrow">{html.escape(sections["trends"].eyebrow)}</span>
        <h2 class="section-title" id="trends-title">{html.escape(sections["trends"].title)}</h2>
        <p class="section-copy">{html.escape(sections["trends"].description or "")}</p>
      </div>
      <div class="trend-grid">
        {_chart_card(divs["closed_by_month"], "closed_by_month", help_id="closed-by-month-help", context=analytics.presentation)}
        {_chart_card(divs["daily_closures"], "daily_closures", help_id="daily-closures-help", context=analytics.presentation)}
        {_chart_card(divs["recent_closures"], "recent_closures", help_id="recent-closures-help", context=analytics.presentation)}
        {_chart_card(divs["backlog_trend"], "backlog_trend", help_id="backlog-trend-help", context=analytics.presentation)}
        {_chart_card(divs["age_trend"], "age_trend", help_id="age-trend-help", context=analytics.presentation)}
      </div>
    </section>

    <section class="dashboard-section" id="staff-panel" data-tab-panel="sections" aria-labelledby="staff-title">
      <div class="section-heading">
        <span class="eyebrow">{html.escape(sections["staff"].eyebrow)}</span>
        <h2 class="section-title" id="staff-title">{html.escape(sections["staff"].title)}</h2>
        <p class="section-copy">{html.escape(sections["staff"].description or "")}</p>
      </div>
      {staff_tabs}
      <div id="staff-volume-panel" data-tab-panel="staff">
        {_chart_card(divs["submitted_by_workload"], "submitted_by_workload", help_id="submitted-by-workload-help", context=analytics.presentation)}
      </div>
      <div id="staff-date-panel" data-tab-panel="staff">
        {_chart_card(divs["submitted_by_date_activity"], "submitted_by_date_activity", help_id="submitted-by-date-help", context=analytics.presentation)}
      </div>
    </section>

    <section class="dashboard-section" id="exceptions-panel" data-tab-panel="sections" aria-labelledby="exceptions-title">
      <div class="section-heading">
        <span class="eyebrow">{html.escape(sections["exceptions"].eyebrow)}</span>
        <h2 class="section-title" id="exceptions-title">{html.escape(sections["exceptions"].title)}</h2>
      </div>
      <div class="table-container" id="problem-rows-table">
        <div class="table-card-header">
          <div class="card-heading">
            <h2>{html.escape(observation_copy.title)}</h2>
            {_help_control(observation_copy.title, observation_copy.help_text, help_id="problem-rows-table-help")}
          </div>
        </div>
        {observation_controls(analytics.exceptions)}
        <div class="table-scroll" tabindex="0" role="region" aria-label="Case observations; scroll to view all columns">{_table_html(analytics.exceptions)}</div>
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
    {_process_guide_html()}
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
