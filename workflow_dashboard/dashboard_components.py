"""Reusable HTML components, legends, pills, controls, KPIs, and process guide."""

from __future__ import annotations

import html
import json

import pandas as pd
import plotly.graph_objects as go

from . import dashboard_content as content
from .analytics import AnalyticsBundle
from .charts.common import (
    format_month_day,
    status_bar_token,
    workflow_step_role,
)
from .charts.trends import view_has_mtd
from .dashboard_assets import json_for_script
from .dashboard_views import TimeSeriesView, recent_closures_series
from .number_format import format_one_decimal


def eyebrow_html(text: str) -> str:
    return f'<span class="eyebrow">{html.escape(text)}</span>' if text.strip() else ""


def help_control(label: str, help_text: str, *, help_id: str) -> str:
    about_label = content.COMMON.about_label_template.format(label=label)
    return f"""
      <span class="help-control">
        <button type="button" class="info-button" aria-label="{html.escape(about_label)}" aria-describedby="{html.escape(help_id)}"><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4m0-4h.01"/></svg></button>
        <span class="info-tooltip" id="{html.escape(help_id)}" role="tooltip">{html.escape(help_text)}</span>
      </span>
    """


def role_legend_html(labels: list[object]) -> str:
    """Render a quiet ownership key above role-colored workflow step charts."""
    if not labels:
        return ""
    roles = {workflow_step_role(label) for label in labels}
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


def count_pill_text(count: int, singular: str, plural: str) -> str:
    return f"{count:,} {singular if count == 1 else plural}"


def aging_count_pill(table: pd.DataFrame) -> str:
    if table.empty or not {"age_valid_count", "age_total_count"}.issubset(table.columns):
        return count_pill_text(0, "open case", "open cases")
    valid = int(pd.to_numeric(table["age_valid_count"], errors="coerce").fillna(0).sum())
    total = int(pd.to_numeric(table["age_total_count"], errors="coerce").fillna(0).sum())
    if valid == total:
        return count_pill_text(total, "open case", "open cases")
    return f"{valid:,} of {total:,} open cases"


def matrix_count_pill(table: pd.DataFrame) -> str:
    if table.empty or not {"step_order", "step_total", "excluded_age_count"}.issubset(
        table.columns
    ):
        return count_pill_text(0, "open case", "open cases")
    steps = table[["step_order", "step_total", "excluded_age_count"]].drop_duplicates(
        subset=["step_order"]
    )
    total = int(pd.to_numeric(steps["step_total"], errors="coerce").fillna(0).sum())
    excluded = int(
        pd.to_numeric(steps["excluded_age_count"], errors="coerce").fillna(0).sum()
    )
    valid = max(0, total - excluded)
    if excluded == 0:
        return count_pill_text(total, "open case", "open cases")
    return f"{valid:,}/{total:,} open cases aged"


def recent_closures_count_pill(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
    *,
    time_series: TimeSeriesView | None = None,
) -> str:
    if time_series is not None:
        return f"{time_series.recent_closures_total:,} completed"
    recent = recent_closures_series(table, generated_at)
    total = int(recent["closed_count"].sum()) if recent is not None else 0
    return f"{total:,} completed"


def completion_note_text(presentation: content.PresentationContext) -> str:
    """Append undated-completion count once without repeating warning banners."""
    undated = int(presentation.undated_completed_count)
    if undated <= 0:
        return content.COMPLETION_DATE_NOTE
    verb = "case has" if undated == 1 else "cases have"
    return (
        f"{content.COMPLETION_DATE_NOTE} · "
        f"{undated:,} completed {verb} no usable date"
    )


def status_filter_scope_text(presentation: content.PresentationContext) -> str:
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


def status_mix_visual(table: pd.DataFrame) -> str:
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
            status_bar_token(row["status"]),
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

    nonzero = [
        (label, count, share, token)
        for label, count, share, token in entries
        if count > 0
    ]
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


def risk_swatch_svg(symbol: str, color: str) -> str:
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


def chart_category_list(fig: go.Figure, key: str) -> str:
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
        f"{risk_swatch_svg(symbol, color)}"
        f'<span class="category-name">{html.escape(str(label))}</span>'
        f'<span class="category-count">{html.escape(count)}</span></button></li>'
        for index, label, color, symbol, count in rows
    )
    return f'<ul class="chart-category-list" aria-label="Chart categories">{items}</ul>'


def trend_view_summary(view: go.Figure, key: str) -> str:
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
        peak_date = (
            format_month_day(dates[peak_index]) if peak_index < len(dates) else ""
        )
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
            peak_label = str(ticktext[peak_index]).removesuffix(
                content.COMMON.month_to_date_suffix
            )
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
        return (
            f"Latest {values[-1]:,} · Peak {max(values):,} · "
            f"{day_count:,} {day_label}"
        )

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


def daily_closures_legend() -> str:
    return (
        '<ul class="trend-legend" aria-label="Chart series">'
        '<li><span class="trend-swatch" data-trend-series="daily" aria-hidden="true"></span>'
        f"{html.escape(content.CHART_LABELS.daily_closures)}</li>"
        '<li><span class="trend-swatch" data-trend-series="average" aria-hidden="true"></span>'
        f"{html.escape(content.CHART_LABELS.seven_day_average)}</li>"
        "</ul>"
    )


def monthly_closures_legend(has_mtd: bool) -> str:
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


def trend_meta_html(plot_id: str, summary: str, legend: str = "") -> str:
    if not summary and not legend:
        return ""
    summary_html = (
        f'<p class="trend-summary" data-trend-summary="{html.escape(plot_id, quote=True)}">'
        f"{html.escape(summary)}</p>"
        if summary
        else ""
    )
    return f'<div class="trend-meta-row">{summary_html}{legend}</div>'


def trend_controls_parts(
    views: dict[str, go.Figure],
    key: str,
    context: content.PresentationContext = content.DEFAULT_PRESENTATION_CONTEXT,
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
    payload = json_for_script(
        {
            year: {
                **json.loads(view.to_json()),
                "summary": trend_view_summary(view, key),
                "hasMtd": view_has_mtd(view, key),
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


def trend_controls(
    views: dict[str, go.Figure],
    key: str,
    context: content.PresentationContext = content.DEFAULT_PRESENTATION_CONTEXT,
) -> str:
    controls, script = trend_controls_parts(views, key, context)
    return controls + script


def staff_activity_controls_parts(
    views: dict[str, go.Figure],
    summaries: dict[str, str],
    default_key: str,
    context: content.PresentationContext = content.DEFAULT_PRESENTATION_CONTEXT,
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
    payload = json_for_script(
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


def chart_card(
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
    context: content.PresentationContext = content.DEFAULT_PRESENTATION_CONTEXT,
) -> str:
    chart_copy = content.CHART_CONTENT[chart_key].formatted(context)
    note = ""
    if show_completion_note:
        note = (
            '<p class="section-copy completion-date-note">'
            f"{html.escape(completion_note_text(context))}</p>"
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
          {help_control(chart_copy.title, chart_copy.help_text, help_id=help_id)}
          {pill_html}
          {header_controls}
          {header_link}
        </div>
        {lead_html}
        {note}
        {div}
      </div>
    """


def kpi_html(analytics: AnalyticsBundle) -> str:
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
            {help_control(kpi.label, kpi.help_text, help_id=f"kpi-help-{index}")}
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
          {help_control(backlog_label, "Open cases older than the configured backlog threshold. Cases without a valid age are excluded.", help_id="kpi-help-backlog")}
        </div><div class="kpi-value-row"><strong>{analytics.snapshot_metrics["backlog_count"]:,}</strong></div>
      </div>'''
    primary = "".join(
        cards[key]
        for key in (
            "in_the_works",
            "backlog",
            "cases_closed_today",
            "notable_observations",
        )
    )
    supporting = "".join(
        cards[key]
        for key in (
            "total_records",
            "total_cases_closed",
            "typical_wait_time",
            "typical_idle_time",
        )
    )
    return (
        f'<div class="kpi-grid">{primary}'
        '<button type="button" id="toggle-supporting-metrics" class="guide-button" aria-controls="supporting-metrics" aria-expanded="true" hidden>More metrics</button>'
        f'<div id="supporting-metrics" class="supporting-metrics">{supporting}</div></div>'
    )


def overview_actions_html(analytics: AnalyticsBundle) -> str:
    table = analytics.chart_tables["age_idle_action_matrix"]
    risk_count = int(table["action_bucket"].eq("backlog_stale").sum())
    idle_days = f"{analytics.presentation.stale_idle_days:g}"
    risk_tag = (
        'a href="#action-group-backlog_stale"'
        if risk_count
        else 'div aria-disabled="true"'
    )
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


def process_guide_html(
    context: content.PresentationContext = content.DEFAULT_PRESENTATION_CONTEXT,
) -> str:
    legend = content.WORKFLOW_LEGEND
    role_key = role_legend_html([item.title for item in legend.items])
    phases_html = []
    for phase in content.WORKFLOW_PHASES:
        step_items = []
        for idx in phase.step_indices:
            item = legend.items[idx]
            role = workflow_step_role(item.title)
            step_items.append(f"""
              <li class="legend-item" data-role="{html.escape(role)}">
                <span class="legend-number" aria-hidden="true">{idx + 1}</span>
                <div class="legend-step-body">
                  <h3>{html.escape(item.title)}</h3>
                  <p>{html.escape(context.format(item.description))}</p>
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
    eyebrow_html_str = (
        f'<span class="eyebrow">{html.escape(legend.eyebrow)}</span>'
        if legend.eyebrow
        else ""
    )
    return f"""
    <dialog class="workflow-guide" id="workflow-guide" aria-labelledby="workflow-legend-title">
      <div class="guide-header">
        <div class="guide-header-copy">
          {eyebrow_html_str}
          <h2 class="section-title" id="workflow-legend-title">{html.escape(legend.title)}</h2>
          <p class="guide-subtitle">{html.escape(context.format(legend.description))}</p>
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
            <span class="report-about-meta">{html.escape(context.office_team)}</span>
          </div>
          <div class="report-about-body">
            {"".join(f"<p>{html.escape(context.format(paragraph))}</p>" for paragraph in content.PAGE.intro_paragraphs)}
          </div>
        </section>
      </div>
    </dialog>
    """
