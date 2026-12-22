"""Age vs. idle-time risk scatter plot."""

from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go

from .. import dashboard_content as content
from .. import theme
from ..number_format import format_one_decimal
from ..time_utils import dashboard_time_series
from .common import (
    MUTED,
    PRIMARY_DARK,
    base_layout,
    category_index,
    category_key,
    empty_figure,
    shaded_role_colors,
)


def sqrt_axis_ticks(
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


def age_idle_action_matrix_chart(table: pd.DataFrame) -> go.Figure:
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
        return empty_figure(title)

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
    x_tickvals, x_ticktext = sqrt_axis_ticks(maximum_age, backlog_days, old_days)
    y_tickvals, y_ticktext = sqrt_axis_ticks(maximum_idle, stale_days)
    x_max = max(x_tickvals) * 1.02
    y_max = max(y_tickvals) * 1.02
    backlog_x = math.sqrt(backlog_days)
    old_x = math.sqrt(old_days)
    stale_y = math.sqrt(stale_days)

    fig = go.Figure()
    known_order = {
        category_key(step): index
        for index, step in enumerate(content.WORKFLOW_STEP_ORDER)
    }
    step_names = sorted(
        table["step_name"].drop_duplicates().tolist(),
        key=lambda name: (
            known_order.get(category_key(name), len(known_order)),
            str(name).casefold(),
        ),
    )
    step_colors = shaded_role_colors(step_names)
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
                    symbol=[
                        "circle",
                        "square",
                        "diamond",
                        "cross",
                        "triangle-up",
                        "star",
                    ][category_index(step_name) % 6],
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
                width=theme.number(
                    "chart-threshold-width"
                    if index != 1
                    else "chart-aged-threshold-width"
                ),
                dash=theme.value(
                    "chart-threshold-dash"
                    if index != 1
                    else "chart-aged-threshold-dash"
                ),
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

    base_layout(fig, title, height=theme.number("chart-height-risk"))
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
