"""Overview and detailed horizontal workload bar charts."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from .. import dashboard_content as content
from .. import theme
from ..number_format import format_one_decimal
from .common import TEXT, base_layout, category_colors, empty_figure, wrap_label


def bar_chart(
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
        return empty_figure(title)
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
            y=[wrap_label(value) for value in ordered[label_col]],
            orientation="h",
            marker=dict(
                color=category_colors(
                    ordered[label_col].tolist(),
                    color_dimension,
                    category_order=category_order,
                ),
                line=dict(
                    color=theme.value("chart-bar-border"),
                    width=(
                        0
                        if color_dimension in {"workflow_role", "staff_uniform"}
                        else theme.number("chart-bar-border-width")
                    ),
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
        height = max(
            height,
            theme.number("chart-bar-height-base")
            + theme.number("chart-bar-row-height") * len(ordered),
        )
    base_layout(fig, title, height=height)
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


def workload_bar_chart(
    table: pd.DataFrame,
    label_col: str,
    value_col: str,
    title: str,
    *,
    value_label: str = content.CHART_LABELS.records,
    color_dimension: str = "generic",
    category_order: tuple[str, ...] = (),
    preordered: bool = False,
) -> go.Figure:
    """Direct-labeled horizontal bar chart showing counts and shares."""
    if table.empty:
        return empty_figure(title)

    if preordered:
        ordered = table.reset_index(drop=True)
    else:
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
    colors = category_colors(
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
            y=[wrap_label(value, 24) for value in raw_labels],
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
    base_layout(fig, title, height=height)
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
