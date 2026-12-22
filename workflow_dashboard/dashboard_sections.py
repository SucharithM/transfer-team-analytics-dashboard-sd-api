"""Ordered section renderers for the seven standalone dashboard panels."""

from __future__ import annotations

import html

import pandas as pd

from . import dashboard_content as content
from .analytics import AnalyticsBundle
from .dashboard_assets import ScriptRegistry, json_for_script
from .dashboard_components import (
    aging_count_pill,
    chart_card,
    completion_note_text,
    count_pill_text,
    eyebrow_html,
    help_control,
    kpi_html,
    matrix_count_pill,
    overview_actions_html,
    recent_closures_count_pill,
    role_legend_html,
    status_filter_scope_text,
)
from .dashboard_drilldowns import open_case_drilldown_section
from .dashboard_navigation import tab_bar
from .dashboard_observations import (
    observation_controls,
    observation_table_html,
    observation_value,
)
from .dashboard_views import (
    EvaluationSummaryView,
    ObservationTableView,
    StaffActivityView,
    StaffVolumeView,
    TimeSeriesView,
    prepare_evaluation_summary,
    prepare_staff_volume,
)
from .number_format import format_one_decimal
from .time_utils import dashboard_time_series


def age_idle_action_matrix_card(
    div: str,
    table: pd.DataFrame,
    *,
    scripts: ScriptRegistry | None = None,
) -> str:
    """Render Risk action controls and an initially hidden case drilldown."""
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
        count_pill_text(valid_count, "open case", "open cases")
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
    matrix_data = json_for_script(rows)
    card_body = f"""
      <div class="chart-container action-matrix-card"
           role="region" aria-label="{html.escape(chart_copy.title)}">
        <div class="card-heading">
          <h2>{html.escape(chart_copy.title)}</h2>
          {help_control(chart_copy.title, chart_copy.help_text, help_id="age-idle-action-matrix-help")}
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
    labels_data = json_for_script(bucket_labels)
    card_scripts = (
        f'\n        <script type="application/json" id="age-idle-action-data">{matrix_data}</script>'
        f'\n        <script type="application/json" id="age-idle-action-labels">{labels_data}</script>'
    )
    if scripts is not None:
        scripts.register_fragment(card_scripts)
    return card_body + card_scripts + "\n      </div>\n    "


def evaluation_type_count_pill(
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
        return count_pill_text(0, "case", "cases")
    type_label = "type" if view.type_count == 1 else "types"
    case_label = "case" if view.total_cases == 1 else "cases"
    return f"{view.type_count:,} {type_label} · {view.total_cases:,} {case_label}"


def evaluation_pct_cell(rate: object) -> str:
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


def evaluation_timing_cell(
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


def evaluation_type_summary_html(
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
            '<div class="empty-table">'
            f"{html.escape(table_copy.empty_message)}</div>"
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
            name_inner = (
                f'<span class="eval-type-static">{html.escape(eval_type)}</span>'
            )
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
            f"{clickable_attr}"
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
            evaluation_pct_cell(row.completion_rate),
            f'<td class="{backlog_class}">{backlog_count:,}</td>',
            evaluation_timing_cell(
                row.median_open_age_days,
                row.open_age_valid_count,
                in_progress_count,
            ),
            evaluation_timing_cell(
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
            evaluation_pct_cell(totals.completion_rate),
            f'<td class="{overall_backlog_class}">{totals.backlog_count:,}</td>',
            evaluation_timing_cell(
                totals.median_open_age_days,
                totals.open_age_valid_count,
                totals.open_count,
            ),
            evaluation_timing_cell(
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


def evaluation_type_card(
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
    count_pill = evaluation_type_count_pill(summary, evaluation_view=view)
    backlog_days = f"{analytics.presentation.backlog_age_days:g}"
    table_markup = evaluation_type_summary_html(summary, evaluation_view=view)
    scope_text = status_filter_scope_text(analytics.presentation)
    scope_html = (
        f'<p class="eval-scope-note">{html.escape(scope_text)}</p>'
        if scope_text
        else ""
    )

    if summary.empty:
        empty_meta = (
            f'<div class="eval-table-meta">{scope_html}</div>' if scope_html else ""
        )
        return f"""
      <div class="table-container evaluation-type-table-container" id="evaluation-type-summary-table" role="region" aria-label="{html.escape(table_copy.title)}">
        <div class="table-card-header">
          <div class="card-heading">
            <h2>{html.escape(table_copy.title)}</h2>
            {help_control(table_copy.title, analytics.presentation.format(table_copy.help_text), help_id="evaluation-type-summary-table-help")}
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
            {help_control(table_copy.title, analytics.presentation.format(table_copy.help_text), help_id="evaluation-type-summary-table-help")}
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


def staff_volume_count_pill(
    table: pd.DataFrame,
    *,
    staff_volume: StaffVolumeView | None = None,
) -> str:
    if staff_volume is not None:
        if not staff_volume.rows:
            return count_pill_text(0, "case", "cases")
        named_count = staff_volume.named_submitter_count
        has_missing = staff_volume.has_missing_submitter
        total_cases = staff_volume.total_cases
    else:
        if table.empty or not {"owner", "count"}.issubset(table.columns):
            return count_pill_text(0, "case", "cases")
        owners = table["owner"].astype(str)
        is_missing = owners.eq(content.MISSING_SUBMITTER)
        has_missing = bool(is_missing.any())
        named_count = int((~is_missing).sum())
        total_cases = int(
            pd.to_numeric(table["count"], errors="coerce").fillna(0).sum()
        )
    if has_missing:
        staff_label = "named submitter" if named_count == 1 else "named submitters"
    else:
        staff_label = "submitter" if named_count == 1 else "submitters"
    case_label = "case" if total_cases == 1 else "cases"
    return f"{named_count:,} {staff_label} · {total_cases:,} {case_label}"


def staff_volume_card(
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
    count_pill = staff_volume_count_pill(workload, staff_volume=volume_view)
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
          {help_control(chart_copy.title, chart_copy.help_text, help_id="submitted-by-workload-help")}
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


def render_overview_section(
    analytics: AnalyticsBundle,
    divs: dict[str, str],
    *,
    open_role_legend: str,
    generated: str = "",
) -> str:
    page_copy = content.PAGE
    section = content.SECTION_CONTENT["overview"]
    intro_html = '<p class="header-intro">A clear snapshot of transfer credit workload, progress, and cases to review.</p>'
    generated_html = (
        f'<p class="print-generated-at">{html.escape(page_copy.generated_prefix)} {html.escape(generated)}</p>'
        if generated
        else ""
    )
    return f"""    <div id="overview-panel" data-tab-panel="sections" aria-labelledby="overview-title">
    <header class="dashboard-header">
      <div class="header-top">
        <span class="eyebrow">{html.escape(analytics.presentation.team_name)}</span>
        <div class="header-print-meta">
          {generated_html}
          <p class="authorship-credit print-credit"><span>{html.escape(page_copy.authorship_prefix)} </span><strong>{html.escape(page_copy.author_name)}</strong></p>
        </div>
      </div>
      <h1>{html.escape(analytics.dashboard_title)}</h1>
      {intro_html}
    </header>

    <section class="dashboard-section" aria-labelledby="overview-title">
      <div class="section-heading">
        {eyebrow_html(section.eyebrow)}
        <h2 class="section-title" id="overview-title">{html.escape(section.title)}</h2>
      </div>
      {kpi_html(analytics)}
      <div class="overview-charts">
        <article class="chart-container" aria-label="Open cases by workflow step"><div class="card-heading"><h2>Open cases by workflow step</h2><a class="overview-link" href="#case-metrics-panel">Explore workload →</a></div>{open_role_legend}{divs["overview_steps"]}</article>
        {chart_card(divs["overview_completions"], "recent_closures", help_id="overview-completions-help", header_link='<a class="overview-link" href="#trends-panel">Explore trends →</a>', show_completion_note=True, context=analytics.presentation)}
        {overview_actions_html(analytics)}
      </div>
    </section>
    </div>"""


def render_operations_section(
    analytics: AnalyticsBundle,
    divs: dict[str, str],
    *,
    staff_volume: StaffVolumeView,
    open_role_legend: str,
    aging_role_legend: str,
) -> str:
    section = content.SECTION_CONTENT["operations"]
    workload_tabs = tab_bar(
        "operations",
        section.title,
        (
            ("case-metrics-panel", "Case breakdown"),
            ("aging-panel", "Case aging"),
        ),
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
    return f"""    <section class="dashboard-section" id="operations-panel" data-tab-panel="sections" aria-labelledby="operations-title">
      <div class="section-heading">
        {eyebrow_html(section.eyebrow)}
        <h2 class="section-title" id="operations-title">{html.escape(section.title)}</h2>
        <p class="section-copy">{html.escape(section.description or "")}</p>
      </div>
      {workload_tabs}
      <div id="case-metrics-panel" data-tab-panel="operations">
      <div class="case-metrics-grid">
        {chart_card(divs["status_mix"], "status_mix", help_id="status-mix-help", extra_class="status-mix-card", count_pill=count_pill_text(status_total_count, "total case", "total cases"), context=analytics.presentation)}
        {chart_card(divs["in_the_works_by_step"], "in_the_works_by_step", help_id="in-the-works-by-step-help", count_pill=count_pill_text(open_step_total, "open case", "open cases"), lead_html=open_role_legend, context=analytics.presentation)}
        {chart_card(divs["owner_workload"], "owner_workload", help_id="owner-workload-help", count_pill=count_pill_text(submitter_open_total, "open case", "open cases"), context=analytics.presentation)}
      </div>
      </div>
      <div id="aging-panel" data-tab-panel="operations">
      <div class="aging-grid">
        {chart_card(divs["aging_by_step"], "aging_by_step", help_id="aging-by-step-help", count_pill=aging_count_pill(analytics.chart_tables["aging_by_step"]), lead_html=aging_role_legend, context=analytics.presentation)}
        {chart_card(divs["workflow_aging_matrix"], "workflow_aging_matrix", help_id="workflow-aging-matrix-help", extra_class="chart-container-wide", count_pill=matrix_count_pill(analytics.chart_tables["workflow_aging_matrix"]), lead_html=f'<p class="action-matrix-coverage">Strict backlog (&gt;{analytics.presentation.backlog_age_days:g} days): {analytics.snapshot_metrics["backlog_count"]:,}</p>', context=analytics.presentation)}
      </div>
      </div>
    </section>"""


def render_risk_section(matrix_card: str) -> str:
    section = content.SECTION_CONTENT["risk"]
    return f"""    <section class="dashboard-section" id="risk-panel" data-tab-panel="sections" aria-labelledby="risk-title">
      <div class="section-heading">
        {eyebrow_html(section.eyebrow)}
        <h2 class="section-title" id="risk-title">{html.escape(section.title)}</h2>
        <p class="section-copy">{html.escape(section.description or "")}</p>
      </div>
      <div class="risk-grid">
        {matrix_card}
      </div>
    </section>"""


def render_evaluation_types_section(
    analytics: AnalyticsBundle,
    *,
    evaluation_view: EvaluationSummaryView,
) -> str:
    section = content.SECTION_CONTENT["evaluation_types"]
    card_html = evaluation_type_card(analytics, evaluation_view=evaluation_view)
    return f"""    <section class="dashboard-section" id="evaluation-types-panel" data-tab-panel="sections" aria-labelledby="evaluation-types-title">
      <div class="section-heading">
        {eyebrow_html(section.eyebrow)}
        <h2 class="section-title" id="evaluation-types-title">{html.escape(section.title)}</h2>
        <p class="section-copy">{html.escape(section.description or "")}</p>
      </div>
      {card_html}
    </section>"""


def render_trends_section(
    analytics: AnalyticsBundle,
    divs: dict[str, str],
    trend_controls: dict[str, str],
    *,
    time_series: TimeSeriesView,
) -> str:
    section = content.SECTION_CONTENT["trends"]
    trends_tabs = tab_bar(
        "trends",
        section.title,
        (
            ("trends-completions-panel", "Completions"),
            ("trends-history-panel", "Backlog & aging"),
        ),
    )
    recent_pill = recent_closures_count_pill(
        analytics.chart_tables["daily_closures"],
        analytics.generated_at,
        time_series=time_series,
    )
    return f"""    <section class="dashboard-section" id="trends-panel" data-tab-panel="sections" aria-labelledby="trends-title">
      <div class="section-heading">
        {eyebrow_html(section.eyebrow)}
        <h2 class="section-title" id="trends-title">{html.escape(section.title)}</h2>
        <p class="section-copy">{html.escape(section.description or "")}</p>
      </div>
      {trends_tabs}
      <div id="trends-completions-panel" data-tab-panel="trends">
        <p class="section-copy completion-date-note trends-subtab-note">{html.escape(completion_note_text(analytics.presentation))}</p>
        <div class="trend-completions-grid">
          {chart_card(divs["daily_closures"], "daily_closures", help_id="daily-closures-help", extra_class="trend-hero-card", header_controls=trend_controls.get("daily_closures", ""), context=analytics.presentation)}
          {chart_card(divs["closed_by_month"], "closed_by_month", help_id="closed-by-month-help", header_controls=trend_controls.get("closed_by_month", ""), context=analytics.presentation)}
          {chart_card(divs["recent_closures"], "recent_closures", help_id="recent-closures-help", count_pill=recent_pill, context=analytics.presentation)}
        </div>
      </div>
      <div id="trends-history-panel" data-tab-panel="trends">
        <div class="trend-history-grid">
          {chart_card(divs["backlog_trend"], "backlog_trend", help_id="backlog-trend-help", header_controls=trend_controls.get("backlog_trend", ""), context=analytics.presentation)}
          {chart_card(divs["age_trend"], "age_trend", help_id="age-trend-help", header_controls=trend_controls.get("age_trend", ""), context=analytics.presentation)}
        </div>
      </div>
    </section>"""


def render_staff_section(
    analytics: AnalyticsBundle,
    df: pd.DataFrame,
    divs: dict[str, str],
    trend_controls: dict[str, str],
    *,
    staff_volume: StaffVolumeView,
    staff_activity: StaffActivityView,
) -> str:
    section = content.SECTION_CONTENT["staff"]
    volume_card = staff_volume_card(
        divs["submitted_by_workload"],
        analytics,
        df,
        staff_volume=staff_volume,
    )
    excluded_dated = staff_activity.excluded_dated
    staff_date_exclusion_html = (
        '<p class="action-matrix-coverage">'
        f"{excluded_dated:,} {'case' if excluded_dated == 1 else 'cases'} "
        "excluded for missing or invalid submission dates</p>"
        if excluded_dated
        else ""
    )
    date_card = chart_card(
        divs["submitted_by_date_activity"],
        "submitted_by_date_activity",
        help_id="submitted-by-date-help",
        extra_class="chart-container-wide",
        header_controls=trend_controls.get("submitted_by_date_activity", ""),
        lead_html=staff_date_exclusion_html,
        context=analytics.presentation,
    )
    return f"""    <section class="dashboard-section" id="staff-panel" data-tab-panel="sections" aria-labelledby="staff-title">
      <div class="section-heading">
        {eyebrow_html(section.eyebrow)}
        <h2 class="section-title" id="staff-title">{html.escape(section.title)}</h2>
        <p class="section-copy">{html.escape(section.description or "")}</p>
      </div>
      <div class="staff-metric-note" role="note" aria-label="Submission activity metric scope">
        <svg class="staff-metric-note-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <circle cx="12" cy="12" r="9"/><path d="M12 16v-4m0-4h.01"/>
        </svg>
        <p>{html.escape(content.SUBMISSION_ACTIVITY_NOTE)}</p>
      </div>
      <div class="staff-grid">
        {volume_card}
        {date_card}
      </div>
    </section>"""


def render_observations_section(observations_view: ObservationTableView) -> str:
    section = content.SECTION_CONTENT["exceptions"]
    observation_copy = content.OBSERVATION_TABLE
    shown_exceptions = observations_view.shown_count
    table_summary = observation_copy.summary_template.format(
        shown=shown_exceptions,
        total=observations_view.total_count,
    )
    return f"""    <section class="dashboard-section" id="exceptions-panel" data-tab-panel="sections" aria-labelledby="exceptions-title">
      <div class="section-heading">
        {eyebrow_html(section.eyebrow)}
        <h2 class="section-title" id="exceptions-title">{html.escape(section.title)}</h2>
        <p class="section-copy">{html.escape(section.description or "")}</p>
      </div>
      <div class="table-container" id="problem-rows-table">
        <div class="table-card-header">
          <div class="card-heading">
            <h2>{html.escape(observation_copy.title)}</h2>
            {help_control(observation_copy.title, observation_copy.help_text, help_id="problem-rows-table-help")}
            <span class="card-count-pill">{html.escape(count_pill_text(shown_exceptions, "case", "cases"))}</span>
          </div>
        </div>
        {observation_controls(observations_view.exceptions, owner_display_names=observations_view.owner_display_names)}
        <div class="table-scroll" tabindex="0" role="region" aria-label="Case observations; scroll to view all columns">{observation_table_html(observations_view.exceptions, context=observations_view.presentation, owner_display_names=observations_view.owner_display_names)}</div>
        <div class="table-card-footer">
          <span class="table-summary" role="status" aria-live="polite">{html.escape(table_summary)}</span>
          <span class="print-table-summary">{html.escape(table_summary)}</span>
        </div>
      </div>
    </section>"""


def step_role_legends(analytics: AnalyticsBundle) -> tuple[str, str]:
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
    return role_legend_html(open_step_labels), role_legend_html(aging_step_labels)
