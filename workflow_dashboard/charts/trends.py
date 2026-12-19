"""Completions, history lines, and year-sliced trend figures."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from .. import dashboard_content as content
from .. import theme
from ..dashboard_views import latest_daily_history, recent_closures_series
from ..number_format import format_one_decimal
from ..time_utils import dashboard_time_series
from .common import (
    MUTED,
    PRIMARY,
    TEXT,
    base_layout,
    empty_figure,
    has_internal_gaps,
    line_marker_sizes,
)

TREND_KEYS = {
    "closed_by_month",
    "daily_closures",
    "recent_closures",
    "backlog_trend",
    "age_trend",
}

_UNSET_RECENT = object()


def apply_age_reference_line(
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


def line_chart(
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
    preselected: bool = False,
) -> go.Figure:
    if history.empty or metric not in history.columns:
        return empty_figure(title)
    if not preselected:
        history = latest_daily_history(history)
    if history.empty:
        return empty_figure(title)
    empty_message = None
    if history[metric].isna().all():
        total = (
            history.get(coverage_columns[1], pd.Series(dtype=float)).sum()
            if coverage_columns
            else 0
        )
        empty_message = (
            content.COMMON.insufficient_data if total else content.COMMON.empty_figure
        )
    local_run_times = dashboard_time_series(history["generated_at"])
    run_time_labels = local_run_times.dt.strftime("%Y-%m-%d %I:%M %p %Z")
    customdata = run_time_labels
    hovertemplate = "%{customdata}<br>" + y_title + ": %{y}<extra></extra>"
    if one_decimal:
        display_values = [
            format_one_decimal(value, missing=content.COMMON.insufficient_data)
            for value in history[metric]
        ]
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
        and not has_internal_gaps(y_series)
    )
    scatter_kwargs: dict[str, object] = dict(
        x=local_run_times.dt.tz_localize(None).dt.normalize(),
        y=y_series,
        mode="lines+markers",
        connectgaps=False,
        cliponaxis=False,
        line=dict(color=line_color, width=theme.number("chart-line-width")),
        marker=dict(
            size=line_marker_sizes(y_series),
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
    base_layout(fig, title, height=theme.number("chart-height-line"))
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
        dtick=(
            86400000
            if (local_run_times.max() - local_run_times.min()).days <= 7
            else None
        ),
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
        apply_age_reference_line(fig, reference_line[0], reference_line[1], y_series)
    return fig


def daily_closures_chart(table: pd.DataFrame) -> go.Figure:
    title = content.CHART_CONTENT["daily_closures"].title
    required_columns = {"closed_date", "closed_count", "rolling_7_day_avg"}
    if table.empty or not required_columns.issubset(table.columns):
        return empty_figure(title)
    table = table.dropna(subset=["closed_date", "closed_count"])
    if table.empty:
        return empty_figure(title)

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
    base_layout(fig, title, height=theme.number("chart-height-trend-hero"))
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


def recent_closures_chart(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
    *,
    height: float | None = None,
    recent: pd.DataFrame | None | object = _UNSET_RECENT,
) -> go.Figure:
    """Plot closure counts for the seven most recent completed Eastern days."""
    chart_copy = content.CHART_CONTENT["recent_closures"]
    recent_df = (
        recent_closures_series(table, generated_at)
        if recent is _UNSET_RECENT
        else recent
    )
    if recent_df is None:
        return empty_figure(chart_copy.title)
    max_count = int(recent_df["closed_count"].max())

    fig = go.Figure(
        go.Scatter(
            x=recent_df["closed_date"],
            y=recent_df["closed_count"],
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
    base_layout(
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


def closed_by_month_trend(table: pd.DataFrame) -> go.Figure:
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
        return empty_figure(title)

    table = table.dropna(
        subset=["closed_month", "closed_month_label", "closed_count"]
    ).copy()
    table["closed_month_start"] = pd.to_datetime(
        table["closed_month"], format="%Y-%m", errors="coerce"
    )
    table = table.dropna(subset=["closed_month_start"])
    if table.empty:
        return empty_figure(title)

    median_days = [
        (
            format_one_decimal(value, suffix=" days")
            if pd.notna(value)
            else content.COMMON.insufficient_data
        )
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
    base_layout(fig, title, height=theme.number("chart-height-trend"))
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
            + (
                content.COMMON.month_to_date_suffix
                if label.endswith(content.COMMON.month_to_date_suffix)
                else ""
            )
            for date, label in zip(
                table["closed_month_start"], table["closed_month_label"]
            )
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


def trend_dimensions(key: str) -> tuple[float, dict[str, int]]:
    if key == "daily_closures":
        return (
            theme.number("chart-height-trend-hero"),
            theme.margin("chart-margin-trend-daily"),
        )
    if key == "closed_by_month":
        return (
            theme.number("chart-height-trend"),
            theme.margin("chart-margin-trend-monthly"),
        )
    if key == "recent_closures":
        return (
            theme.number("chart-height-trend"),
            theme.margin("chart-margin-line"),
        )
    if key in {"backlog_trend", "age_trend"}:
        return (
            theme.number("chart-height-trend-history"),
            theme.margin("chart-margin-trend-history"),
        )
    return theme.number("chart-height-trend"), theme.margin("chart-margin-trend")


def view_has_mtd(view: go.Figure, key: str) -> bool:
    if key != "closed_by_month" or not view.data:
        return False
    ticktext = getattr(view.layout.xaxis, "ticktext", None)
    if ticktext is None:
        return False
    return any(
        str(label).endswith(content.COMMON.month_to_date_suffix) for label in ticktext
    )


def trend_views(fig: go.Figure, key: str) -> dict[str, go.Figure]:
    """Slice already calculated series, keeping rolling averages and hover data intact."""
    height, margin = trend_dimensions(key)
    fig.update_layout(
        height=height,
        margin={**margin, "autoexpand": key == "closed_by_month"},
    )
    views = {"all": fig}
    if key == "recent_closures" or not fig.data:
        return views
    years = sorted(
        {pd.Timestamp(date).year for trace in fig.data for date in trace.x},
        reverse=True,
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
                if (
                    values is not None
                    and not isinstance(values, str)
                    and len(values) == len(original.x)
                ):
                    setattr(trace, field, [values[i] for i in indices])
            if key == "closed_by_month":
                marker_colors = getattr(original.marker, "color", None)
                if isinstance(marker_colors, (list, tuple)) and len(
                    marker_colors
                ) == len(original.x):
                    trace.marker.color = [marker_colors[i] for i in indices]
                line_colors = getattr(original.marker.line, "color", None)
                if isinstance(line_colors, (list, tuple)) and len(line_colors) == len(
                    original.x
                ):
                    trace.marker.line.color = [line_colors[i] for i in indices]
                line_widths = getattr(original.marker.line, "width", None)
                if isinstance(line_widths, (list, tuple)) and len(line_widths) == len(
                    original.x
                ):
                    trace.marker.line.width = [line_widths[i] for i in indices]
        view.update_xaxes(autorange=True, range=None)
        if key == "daily_closures" and len(view.data) > 1:
            rolling_trace = view.data[1]
            rolling_trace.mode = (
                "lines+markers" if len(rolling_trace.x) <= 14 else "lines"
            )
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
                apply_age_reference_line(
                    view,
                    float(ref_line["value"]),
                    str(ref_line["label"]),
                    view.data[0].y,
                )
        if key == "closed_by_month":
            pairs = [
                (date, label)
                for date, label in zip(
                    fig.layout.xaxis.tickvals, fig.layout.xaxis.ticktext
                )
                if pd.Timestamp(date).year == year
            ]
            view.update_xaxes(
                tickvals=[p[0] for p in pairs], ticktext=[p[1] for p in pairs]
            )
            raw_y = () if view.data[0].y is None else view.data[0].y
            counts = [int(value) for value in raw_y if not pd.isna(value)]
            if counts and max(counts) > 0:
                view.update_yaxes(range=[0, max(counts) * 1.18])
            else:
                view.update_yaxes(autorange=True, range=None)
        elif key in {"backlog_trend", "age_trend"}:
            trace = view.data[0]
            trace.marker.size = line_marker_sizes(trace.y)
            if fill_color is not None:
                raw_y = () if trace.y is None else trace.y
                has_valid = any(not pd.isna(value) for value in raw_y)
                if has_valid and not has_internal_gaps(trace.y):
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
                    autorange=False,
                    tickvals=[day],
                    range=[day - pd.Timedelta(days=1), day + pd.Timedelta(days=1)],
                )
        views[str(year)] = view
    return views
