"""Staff submission volume and date-activity heatmap figures."""

from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go

from .. import dashboard_content as content
from .. import theme
from ..dashboard_views import (
    StaffActivityView,
    StaffVolumeView,
    build_staff_volume_rows,
    prepare_staff_activity,
    staff_activity_summary,
)
from .common import MUTED, TEXT, base_layout, empty_figure, wrap_label


def submitted_by_workload_chart(
    table: pd.DataFrame,
    *,
    open_table: pd.DataFrame | None = None,
    backlog_counts: dict[str, int] | None = None,
    staff_volume: StaffVolumeView | None = None,
) -> go.Figure:
    """Stacked horizontal bar chart: Open anchored left, Completed stacked right."""
    title = content.CHART_CONTENT["submitted_by_workload"].title
    rows = (
        staff_volume.rows
        if staff_volume is not None
        else build_staff_volume_rows(table, open_table, backlog_counts)
    )
    if not rows:
        return empty_figure(title)
    order = [row.owner for row in rows]
    totals = [row.total for row in rows]
    open_counts = [row.open_count for row in rows]
    completed_counts = [row.completed_count for row in rows]
    backlogs = [row.backlog_count for row in rows]
    shares = [row.share_label for row in rows]
    y_labels = [wrap_label(owner, 24) for owner in order]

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
    base_layout(fig, title, height=height)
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
    annotations = [
        dict(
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
        for y_label, total, share in zip(y_labels, totals, shares)
    ]
    fig.update_layout(annotations=annotations)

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


def staff_heatmap_colorscale() -> list[list[float | str]]:
    """Return the five-stop monotonic blue scale starting at --matrix-empty."""
    return [
        [0.0, theme.value("matrix-empty")],
        [0.22, theme.value("heatmap-step-1")],
        [0.50, theme.value("heatmap-step-2")],
        [0.78, theme.value("heatmap-step-3")],
        [1.0, theme.value("heatmap-step-4")],
    ]


def staff_heatmap_scale_html() -> str:
    """Quiet five-step intensity key replacing Plotly's overlapping colorbar."""
    swatches = "".join(
        f'<span class="staff-scale-swatch" data-scale-step="{step}" aria-hidden="true"></span>'
        for step in range(5)
    )
    return (
        '<div class="staff-heatmap-scale" aria-label="Color intensity scale from fewer to more cases">'
        f"<span>Less</span>{swatches}<span>More</span></div>"
    )


def build_staff_heatmap_figure(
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
        return empty_figure(title)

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

    y_labels = [wrap_label(owner, 22) for owner in staff_order]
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
            colorscale=staff_heatmap_colorscale(),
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
    base_layout(fig, title, height=height)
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
    annotations: list[dict[str, object]] = []
    for y_label, counts, intensities in zip(y_labels, count_rows, z_rows):
        for col_label, count, intensity in zip(col_labels, counts, intensities):
            if count <= 0:
                continue
            annotations.append(
                dict(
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
            )

    annotations.append(
        dict(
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
    )
    for y_label, row_total in zip(y_labels, row_totals):
        annotations.append(
            dict(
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
        )
    fig.update_layout(annotations=annotations)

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


def submitted_by_date_activity_views(
    table: pd.DataFrame,
    *,
    staff_order: list[str] | None = None,
    generated_at: pd.Timestamp | None = None,
    staff_activity: StaffActivityView | None = None,
) -> tuple[dict[str, go.Figure], dict[str, str], str]:
    """Build period-sliced staff × date heatmap views, summaries, and default key."""
    title = content.CHART_CONTENT["submitted_by_date_activity"].title
    activity = (
        staff_activity
        if staff_activity is not None
        else prepare_staff_activity(
            table,
            staff_order=staff_order,
            generated_at=generated_at,
        )
    )
    if activity.is_empty:
        return (
            {"all": empty_figure(title)},
            {"all": "No dated submissions in this period"},
            "all",
        )

    rows = list(activity.staff_order)
    views: dict[str, go.Figure] = {}
    summaries: dict[str, str] = {}
    for key, period in activity.periods.items():
        views[key] = build_staff_heatmap_figure(
            [list(row) for row in period.count_rows],
            list(period.col_labels),
            list(period.col_hover_labels),
            rows,
            period_label=period.label,
            granularity=period.granularity,
            x_title=period.x_title,
            tick_indices=(
                list(period.tick_indices) if period.tick_indices is not None else None
            ),
        )
        summaries[key] = period.summary
    return views, summaries, activity.default_key


def submitted_by_date_heatmap(
    table: pd.DataFrame,
    *,
    staff_order: list[str] | None = None,
    generated_at: pd.Timestamp | None = None,
    period_key: str | None = None,
) -> go.Figure:
    views, _, default_key = submitted_by_date_activity_views(
        table,
        staff_order=staff_order,
        generated_at=generated_at,
    )
    selected = period_key if period_key in views else default_key
    return views[selected]


__all__ = [
    "build_staff_heatmap_figure",
    "staff_activity_summary",
    "staff_heatmap_colorscale",
    "staff_heatmap_scale_html",
    "submitted_by_date_activity_views",
    "submitted_by_date_heatmap",
    "submitted_by_workload_chart",
]
