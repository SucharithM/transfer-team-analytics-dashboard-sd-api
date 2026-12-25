"""Open-case aging bar and workflow aging matrix figures."""

from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go

from .. import dashboard_content as content
from .. import theme
from ..analytics import AGING_BAND_LABELS
from ..number_format import format_one_decimal
from .common import (
    AGING_RISK_COLORS,
    MUTED,
    PRIMARY_DARK,
    TEXT,
    base_layout,
    category_colors,
    empty_figure,
    wrap_label,
)


def aging_by_step_chart(
    table: pd.DataFrame,
    *,
    overall_age_days: float | None = None,
) -> go.Figure:
    title = content.CHART_CONTENT["aging_by_step"].title
    required_columns = {"step_name", "age_days"}
    if table.empty or not required_columns.issubset(table.columns):
        return empty_figure(title)

    table = table.dropna(subset=["step_name"]).copy()
    if table.empty:
        return empty_figure(title)

    table = table.sort_values(
        "age_days", ascending=False, na_position="last", kind="stable"
    )
    labels = table.step_name.astype(str).tolist()
    values = [None if pd.isna(v) else float(v) for v in table.age_days]
    display = [
        format_one_decimal(
            v, suffix=" days", missing=content.COMMON.insufficient_data
        )
        for v in values
    ]
    coverage = [
        content.COMMON.valid_count_template.format(
            valid=int(row.get("age_valid_count", 0)),
            total=int(row.get("age_total_count", 0)),
        )
        for _, row in table.iterrows()
    ]
    fig = go.Figure(
        go.Bar(
            x=values,
            y=labels,
            orientation="h",
            text=display,
            textposition="none",
            marker=dict(
                color=category_colors(
                    labels,
                    "workflow_role",
                    active_mask=[v is not None for v in values],
                ),
                line=dict(width=0),
                cornerradius=4,
            ),
            customdata=list(zip(display, coverage)),
            hovertemplate=(
                "%{y}<br>Median Case-Open Age: %{customdata[0]}<br>"
                "%{customdata[1]}<extra></extra>"
            ),
        )
    )
    base_layout(
        fig,
        title,
        height=max(
            theme.number("chart-aging-height-min"),
            theme.number("chart-aging-height-base")
            + theme.number("chart-aging-row-height") * len(table),
        ),
    )
    numeric_values = [v for v in values if v is not None]
    max_x = max(
        numeric_values
        + (
            [float(overall_age_days)]
            if overall_age_days is not None and pd.notna(overall_age_days)
            else []
        )
        + [1.0]
    )
    fig.update_layout(
        margin=theme.margin("chart-margin-aging"),
        plot_bgcolor=theme.value("chart-paper"),
        showlegend=False,
        bargap=theme.number("chart-workload-bar-gap"),
    )
    fig.update_xaxes(
        title=content.CHART_LABELS.days,
        rangemode="tozero",
        range=[0, max_x * 1.08],
        showgrid=True,
        showline=False,
        ticks="",
    )
    fig.update_yaxes(
        autorange="reversed",
        tickmode="array",
        tickvals=labels,
        ticktext=[wrap_label(label, 28) for label in labels],
        showgrid=False,
        showline=True,
        linecolor=theme.value("chart-baseline"),
        ticks="",
    )
    annotations: list[dict[str, object]] = [
        dict(
            x=1.02,
            y=label,
            xref="paper",
            yref="y",
            text=text,
            showarrow=False,
            xanchor="left",
            font=dict(
                color=MUTED if value is None else TEXT,
                size=theme.number("chart-label-size"),
            ),
        )
        for label, value, text in zip(labels, values, display)
    ]
    if overall_age_days is not None and pd.notna(overall_age_days):
        median_x = float(overall_age_days)
        fig.add_shape(
            type="line",
            x0=median_x,
            x1=median_x,
            y0=-0.5,
            y1=len(labels) - 0.5,
            xref="x",
            yref="y",
            layer="above",
            opacity=0.9,
            line=dict(color=theme.value("surface"), width=4),
        )
        fig.add_shape(
            type="line",
            x0=median_x,
            x1=median_x,
            y0=-0.5,
            y1=len(labels) - 0.5,
            xref="x",
            yref="y",
            layer="above",
            line=dict(color=TEXT, width=2, dash="dot"),
        )
        ratio = median_x / (max_x * 1.08)
        anchor = "left" if ratio <= 0.18 else ("right" if ratio >= 0.82 else "center")
        median_text = f"Overall median: {format_one_decimal(median_x, suffix=' days')}"
        annotations.append(
            dict(
                x=median_x,
                y=1.03,
                xref="x",
                yref="paper",
                text=median_text,
                showarrow=False,
                xanchor=anchor,
                yanchor="bottom",
                font=dict(color=TEXT, size=theme.number("chart-font-size")),
            )
        )
    fig.update_layout(annotations=annotations)
    return fig


def workflow_aging_matrix_chart(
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
        return empty_figure(title)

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
        return empty_figure(title)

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

    height = max(
        theme.number("chart-aging-height-min"),
        theme.number("chart-aging-height-base")
        + theme.number("chart-aging-row-height") * len(steps),
    )
    base_layout(fig, title, height=height)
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
        tickangle=0,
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
        ticktext=[wrap_label(value, 28) for value in step_names],
        autorange="reversed",
        showgrid=False,
        automargin=True,
    )
    band_boundaries = {3.0: 0.5, 7.0: 1.5, 14.0: 2.5, 30.0: 3.5, 60.0: 4.5}
    divider_x = band_boundaries.get(float(backlog_age_days))
    annotations: list[dict[str, object]] = []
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
        annotations.append(
            dict(
                x=(divider_x - 0.5) / 2,
                y=1.18,
                xref="x",
                yref="paper",
                text=f"Under {backlog_age_days:g} days",
                showarrow=False,
                xanchor="center",
                yanchor="bottom",
                font=dict(color=MUTED, size=theme.number("chart-small-label-size")),
            )
        )
        annotations.append(
            dict(
                x=(divider_x + len(AGING_BAND_LABELS) - 0.5) / 2,
                y=1.18,
                xref="x",
                yref="paper",
                text=f"{backlog_age_days:g}+ days",
                showarrow=False,
                xanchor="center",
                yanchor="bottom",
                font=dict(color=PRIMARY_DARK, size=theme.number("chart-small-label-size")),
            )
        )
    annotations.append(
        dict(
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
    )
    for step_name, step_total in zip(step_names, steps["step_total"]):
        annotations.append(
            dict(
                x=1.02,
                y=step_name,
                xref="paper",
                yref="y",
                text=f"<b>{int(step_total):,}</b>",
                showarrow=False,
                xanchor="left",
                font=dict(color=TEXT, size=theme.number("chart-font-size")),
            )
        )
    fig.update_layout(annotations=annotations)
    return fig
