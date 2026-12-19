"""Standalone HTML dashboard rendering with embedded Plotly."""

from __future__ import annotations

import html
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from . import dashboard_content as content
from .dashboard_assets import (
    ScriptRegistry,
    content_security_policy_for_markup,
    json_for_script,
)
from .dashboard_navigation import tab_bar
from .dashboard_data import chart_data
from .dashboard_drilldowns import open_case_drilldown_section
from .dashboard_views import (
    EvaluationSummaryView,
    StaffActivityView,
    StaffVolumeView,
    TimeSeriesView,
    build_staff_volume_rows,
    canonical_submitter_map,
    latest_daily_history,
    ordered_submitters,
    prepare_evaluation_summary,
    prepare_observations,
    prepare_open_case_rows,
    prepare_staff_activity,
    prepare_staff_volume,
    prepare_time_series,
    recent_closures_series,
    staff_activity_summary,
)
from .dashboard_observations import (
    format_reason_label,
    observation_controls,
    observation_reason_kind,
    observation_value,
)
from .analytics import (
    AnalyticsBundle,
    submitter_display_map,
)
from .number_format import format_one_decimal
from . import theme
from .time_utils import dashboard_time_series

from .charts.aging import (
    aging_by_step_chart as _aging_by_step_chart,
    workflow_aging_matrix_chart as _workflow_aging_matrix_chart,
)
from .charts.common import (
    AGING_RISK_COLORS,
    CATEGORY_COLORWAY,
    CATEGORY_TOKENS,
    FONT_FAMILY,
    MUTED,
    PRIMARY,
    PRIMARY_DARK,
    STAFF_COLORS,
    STATUS_COLORS,
    SURFACE_MUTED,
    TEXT,
    base_layout as _base_layout,
    category_color as _category_color,
    category_colors as _category_colors,
    category_index as _category_index,
    category_key as _category_key,
    empty_figure as _empty_figure,
    format_generated_at as _format_generated_at,
    format_month_day as _format_month_day,
    has_internal_gaps as _has_internal_gaps,
    line_marker_sizes as _line_marker_sizes,
    shaded_role_colors as _shaded_role_colors,
    shaded_staff_colors as _shaded_staff_colors,
    stable_fallback_color as _stable_fallback_color,
    status_bar_token as _status_bar_token,
    workflow_step_role as _workflow_step_role,
    workflow_step_role_color as _workflow_step_role_color,
    wrap_label as _wrap_label,
)
from .charts.embed import (
    embed_figure,
    ordered_figure_keys,
    plot_div_id,
)
from .charts.risk import (
    age_idle_action_matrix_chart as _age_idle_action_matrix_chart,
    sqrt_axis_ticks as _sqrt_axis_ticks,
)
from .charts.submissions import (
    build_staff_heatmap_figure as _build_staff_heatmap_figure,
    staff_activity_summary as _staff_activity_summary,
    staff_heatmap_colorscale as _staff_heatmap_colorscale,
    staff_heatmap_scale_html as _staff_heatmap_scale_html,
    submitted_by_date_activity_views as _submitted_by_date_activity_views,
    submitted_by_date_heatmap as _submitted_by_date_heatmap,
    submitted_by_workload_chart as _submitted_by_workload_chart,
)
from .charts.trends import (
    TREND_KEYS,
    apply_age_reference_line as _apply_age_reference_line,
    closed_by_month_trend as _closed_by_month_trend,
    daily_closures_chart as _daily_closures_chart,
    line_chart as _line_chart,
    recent_closures_chart as _recent_closures_chart,
    trend_dimensions as _trend_dimensions,
    trend_views as _trend_views,
    view_has_mtd as _view_has_mtd,
)
from .charts.workload import (
    bar_chart as _bar_chart,
    workload_bar_chart as _workload_bar_chart,
)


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
    return latest_daily_history(history)


def _recent_closures_series(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
) -> pd.DataFrame | None:
    """Return the seven most recent completed Eastern days with zero-filled counts."""
    return recent_closures_series(table, generated_at)


def _recent_closures_count_pill(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
    *,
    time_series: TimeSeriesView | None = None,
) -> str:
    if time_series is not None:
        return f"{time_series.recent_closures_total:,} completed"
    recent = _recent_closures_series(table, generated_at)
    total = int(recent["closed_count"].sum()) if recent is not None else 0
    return f"{total:,} completed"


def _ordered_submitters(table: pd.DataFrame) -> list[str]:
    """Return submitters sorted by volume descending with Missing Name Data pinned last."""
    return ordered_submitters(table)


def _canonical_submitter_map(
    analytics: AnalyticsBundle,
    df: pd.DataFrame,
) -> dict[str, str]:
    """Build the full-population canonical submitter display map."""
    return canonical_submitter_map(analytics, df)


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
    staff_volume: StaffVolumeView | None = None,
    staff_activity: StaffActivityView | None = None,
    time_series: TimeSeriesView | None = None,
    scripts: ScriptRegistry | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    chart_content = {
        key: value.formatted(analytics.presentation)
        for key, value in content.CHART_CONTENT.items()
    }
    backlog_days = analytics.presentation.backlog_age_days
    volume_view = (
        staff_volume
        if staff_volume is not None
        else prepare_staff_volume(analytics, df)
    )
    activity_view = (
        staff_activity
        if staff_activity is not None
        else prepare_staff_activity(
            analytics.chart_tables["submitted_by_date_activity"],
            staff_order=volume_view.staff_order,
            generated_at=analytics.generated_at,
            total_report_cases=int(analytics.snapshot_metrics.get("total_records", 0)),
        )
    )
    series_view = (
        time_series
        if time_series is not None
        else prepare_time_series(analytics, history)
    )
    staff_activity_views, staff_activity_summaries, staff_activity_default = (
        _submitted_by_date_activity_views(
            analytics.chart_tables["submitted_by_date_activity"],
            staff_activity=activity_view,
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
            pd.DataFrame(
                {
                    "owner": [row.owner for row in volume_view.open_rows],
                    "count": [row.count for row in volume_view.open_rows],
                }
            ),
            "owner",
            "count",
            chart_content["owner_workload"].title,
            value_label=content.CHART_LABELS.open_cases,
            color_dimension="staff_uniform",
            category_order=analytics.team_members,
            preordered=True,
        ),
        "submitted_by_workload": _submitted_by_workload_chart(
            analytics.chart_tables["submitted_by_workload"],
            staff_volume=volume_view,
        ),
        "submitted_by_date_activity": staff_activity_views[staff_activity_default],
        "backlog_trend": _line_chart(
            series_view.daily_history,
            "backlog_count",
            chart_content["backlog_trend"].title,
            content.CHART_LABELS.backlog,
            line_color=theme.value("trend-backlog-line"),
            fill_color=theme.value("trend-backlog-fill"),
            preselected=True,
        ),
        "daily_closures": _daily_closures_chart(
            analytics.chart_tables["daily_closures"]
        ),
        "closed_by_month": _closed_by_month_trend(
            analytics.chart_tables["closed_by_month"]
        ),
        "age_trend": _line_chart(
            series_view.daily_history,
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
            preselected=True,
        ),
        "recent_closures": _recent_closures_chart(
            analytics.chart_tables["daily_closures"],
            analytics.generated_at,
            recent=series_view.recent_closures,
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
            recent=series_view.recent_closures,
        ),
        **figures,
    }
    divs: dict[str, str] = {}
    header_controls: dict[str, str] = {}
    data_history = series_view.daily_history
    include_plotlyjs: bool | str = True
    for key in ordered_figure_keys(figures):
        fig = figures[key]
        controls_script = ""
        meta_html = ""
        plot_id = plot_div_id(key)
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
        divs[key] = embed_figure(
            key,
            fig,
            include_plotlyjs=include_plotlyjs,
            scripts=scripts,
        )
        if scripts is not None and controls_script:
            scripts.register_fragment(controls_script)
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
        divs[key] += chart_data(
            key,
            title,
            analytics,
            data_history,
            fig,
            staff_volume=volume_view,
            staff_activity=activity_view,
            time_series=series_view,
        )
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
    return json_for_script(value)


def _age_idle_action_matrix_card(
    div: str,
    table: pd.DataFrame,
    *,
    scripts: ScriptRegistry | None = None,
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
    card_body = f"""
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
        </section>"""
    labels_data = _json_for_script(bucket_labels)
    card_scripts = (
        f'\n        <script type="application/json" id="age-idle-action-data">{matrix_data}</script>'
        f'\n        <script type="application/json" id="age-idle-action-labels">{labels_data}</script>'
    )
    if scripts is not None:
        scripts.register_fragment(card_scripts)
    return card_body + card_scripts + "\n      </div>\n    "


def _evaluation_type_count_pill(
    summary: pd.DataFrame,
    *,
    evaluation_view: EvaluationSummaryView | None = None,
) -> str:
    view = (
        evaluation_view
        if evaluation_view is not None
        else prepare_evaluation_summary(summary)
    )
    if view.type_count <= 0:
        return _count_pill_text(0, "case", "cases")
    type_label = "type" if view.type_count == 1 else "types"
    case_label = "case" if view.total_cases == 1 else "cases"
    return f"{view.type_count:,} {type_label} · {view.total_cases:,} {case_label}"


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


def _evaluation_type_summary_html(
    summary: pd.DataFrame,
    *,
    evaluation_view: EvaluationSummaryView | None = None,
) -> str:
    table_copy = content.EVALUATION_TYPE_TABLE
    view = (
        evaluation_view
        if evaluation_view is not None
        else prepare_evaluation_summary(summary)
    )
    if not view.rows:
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
    for row in view.rows:
        eval_type = row.evaluation_type
        total_count = row.total_count
        in_progress_count = row.in_progress_count
        completed_count = row.completed_count
        backlog_count = row.backlog_count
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
            f"{row.completion_rate:.6f}"
            if row.completion_rate is not None
            else ""
        )
        sort_open_age = (
            f"{row.median_open_age_days:.6f}"
            if row.median_open_age_days is not None and in_progress_count > 0
            else ""
        )
        sort_completion = (
            f"{row.median_completion_days:.6f}"
            if row.median_completion_days is not None and completed_count > 0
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
            _evaluation_pct_cell(row.completion_rate),
            f'<td class="{backlog_class}">{backlog_count:,}</td>',
            _evaluation_timing_cell(
                row.median_open_age_days,
                row.open_age_valid_count,
                in_progress_count,
            ),
            _evaluation_timing_cell(
                row.median_completion_days,
                row.completion_valid_count,
                completed_count,
            ),
        ]
        rows.append(f"<tr {row_attrs}>{''.join(cells)}</tr>")

    footer_html = ""
    if view.totals is not None:
        totals = view.totals
        overall_backlog_class = (
            "numeric-cell backlog-cell is-backlog"
            if totals.backlog_count > 0
            else "numeric-cell backlog-cell is-zero"
        )
        footer_cells = [
            '<th scope="row" class="evaluation-type-name">All types</th>',
            f'<td class="numeric-cell">{totals.total_count:,}</td>',
            f'<td class="numeric-cell">{totals.open_count:,}</td>',
            f'<td class="numeric-cell">{totals.completed_count:,}</td>',
            _evaluation_pct_cell(totals.completion_rate),
            f'<td class="{overall_backlog_class}">{totals.backlog_count:,}</td>',
            _evaluation_timing_cell(
                totals.median_open_age_days,
                totals.open_age_valid_count,
                totals.open_count,
            ),
            _evaluation_timing_cell(
                totals.median_completion_days,
                totals.completion_valid_count,
                totals.completed_count,
            ),
        ]
        footer_html = f"<tfoot><tr>{''.join(footer_cells)}</tr></tfoot>"

    return (
        '<table class="data-table evaluation-type-table">'
        f"<thead><tr>{headers}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>{footer_html}</table>"
    )


def _evaluation_type_card(
    analytics: AnalyticsBundle,
    *,
    evaluation_view: EvaluationSummaryView | None = None,
) -> str:
    """Render the Evaluation progress card with sorting and open-case drilldown."""
    table_copy = content.EVALUATION_TYPE_TABLE
    summary = analytics.chart_tables["evaluation_type_summary"]
    view = (
        evaluation_view
        if evaluation_view is not None
        else prepare_evaluation_summary(summary)
    )
    count_pill = _evaluation_type_count_pill(summary, evaluation_view=view)
    backlog_days = f"{analytics.presentation.backlog_age_days:g}"
    table_markup = _evaluation_type_summary_html(summary, evaluation_view=view)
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
{open_case_drilldown_section(
    section_id="evaluation-type-drilldown",
    extra_class="eval-type-drilldown",
    default_title="Selected evaluation type",
    filter_attr="data-eval-filter",
    backlog_days=backlog_days,
)}
      </div>
    """


def _staff_volume_count_pill(
    table: pd.DataFrame,
    *,
    staff_volume: StaffVolumeView | None = None,
) -> str:
    if staff_volume is not None:
        if not staff_volume.rows:
            return _count_pill_text(0, "case", "cases")
        named_count = staff_volume.named_submitter_count
        has_missing = staff_volume.has_missing_submitter
        total_cases = staff_volume.total_cases
    else:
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
    *,
    staff_volume: StaffVolumeView | None = None,
) -> str:
    """Render the stacked Submission volume by staff card with inline open-case drilldown."""
    chart_copy = content.CHART_CONTENT["submitted_by_workload"].formatted(
        analytics.presentation
    )
    workload = analytics.chart_tables["submitted_by_workload"]
    volume_view = (
        staff_volume
        if staff_volume is not None
        else prepare_staff_volume(analytics, df)
    )
    count_pill = _staff_volume_count_pill(workload, staff_volume=volume_view)
    backlog_days = f"{analytics.presentation.backlog_age_days:g}"

    total_cases = volume_view.total_cases
    open_total = volume_view.open_total
    completed_total = volume_view.completed_total

    inspect_options = "".join(
        f'<option value="{html.escape(row.owner, quote=True)}">'
        f"{html.escape(row.owner)} ({row.open_count:,} open)</option>"
        for row in volume_view.rows
        if row.open_count > 0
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
{open_case_drilldown_section(
    section_id="staff-volume-drilldown",
    extra_class="staff-volume-drilldown",
    default_title="Selected submitter",
    filter_attr="data-staff-filter",
    backlog_days=backlog_days,
)}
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
    return content_security_policy_for_markup(markup)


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
    staff_volume = prepare_staff_volume(analytics, df)
    staff_activity = prepare_staff_activity(
        analytics.chart_tables["submitted_by_date_activity"],
        staff_order=staff_volume.staff_order,
        generated_at=analytics.generated_at,
        total_report_cases=int(analytics.snapshot_metrics.get("total_records", 0)),
    )
    time_series = prepare_time_series(analytics, history)
    scripts = ScriptRegistry()
    divs, trend_controls = _plot_components(
        analytics,
        history,
        df=df,
        staff_volume=staff_volume,
        staff_activity=staff_activity,
        time_series=time_series,
        scripts=scripts,
    )
    evaluation_view = prepare_evaluation_summary(
        analytics.chart_tables["evaluation_type_summary"]
    )
    observations_view = prepare_observations(
        analytics, staff_volume=staff_volume, df=df
    )
    open_case_rows = prepare_open_case_rows(
        analytics, staff_volume=staff_volume, df=df
    )
    open_case_data_script = scripts.register_json_script(
        "open-case-drilldown-data", [row.to_dict() for row in open_case_rows]
    )
    matrix_card = _age_idle_action_matrix_card(
        divs["age_idle_action_matrix"],
        analytics.chart_tables["age_idle_action_matrix"],
        scripts=scripts,
    )
    evaluation_type_card = _evaluation_type_card(
        analytics,
        evaluation_view=evaluation_view,
    )
    staff_volume_card = _staff_volume_card(
        divs["submitted_by_workload"],
        analytics,
        df,
        staff_volume=staff_volume,
    )
    print_messages_script = scripts.register_json_script(
        "pdf-export-messages",
        {
            "ready": content.PAGE.save_pdf,
            "preparing": content.PAGE.preparing_pdf,
            "error": content.PAGE.pdf_error,
        },
    )
    application_scripts_html = "\n  ".join(
        (
            scripts.register_script_asset("scripts/tooltips.js"),
            scripts.register_script_asset("scripts/risk.js"),
            scripts.register_script_asset("scripts/drilldowns.js"),
            scripts.register_script_asset("scripts/navigation.js"),
            scripts.register_script_asset("scripts/categories.js"),
            scripts.register_script_asset("scripts/trends.js"),
            scripts.register_script_asset("scripts/chart-data.js"),
            scripts.register_script_asset("scripts/responsive.js"),
            scripts.register_script_asset("scripts/observations.js"),
            print_messages_script,
            scripts.register_script_asset("scripts/print.js"),
        )
    )
    # Build CSP strictly from explicitly registered scripts before any report tables are rendered.
    policy = html.escape(scripts.policy(), quote=True)
    shown_exceptions = observations_view.shown_count
    page_copy = content.PAGE
    sections = content.SECTION_CONTENT
    evaluation_table_copy = content.EVALUATION_TYPE_TABLE
    observation_copy = content.OBSERVATION_TABLE
    intro_html = '<p class="header-intro">A clear snapshot of transfer credit workload, progress, and cases to review.</p>'
    table_summary = observation_copy.summary_template.format(
        shown=shown_exceptions,
        total=observations_view.total_count,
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
        time_series=time_series,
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
    submitter_open_total = sum(row.count for row in staff_volume.open_rows)
    open_role_legend = _role_legend_html(open_step_labels)
    aging_role_legend = _role_legend_html(aging_step_labels)
    excluded_dated = staff_activity.excluded_dated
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
  {open_case_data_script}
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
        {observation_controls(observations_view.exceptions, owner_display_names=observations_view.owner_display_names)}
        <div class="table-scroll" tabindex="0" role="region" aria-label="Case observations; scroll to view all columns">{_table_html(observations_view.exceptions, context=observations_view.presentation, owner_display_names=observations_view.owner_display_names)}</div>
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
  {application_scripts_html}
</body>
</html>
"""
    output_path.write_text(html_text, encoding="utf-8", newline="\n")
    return output_path
