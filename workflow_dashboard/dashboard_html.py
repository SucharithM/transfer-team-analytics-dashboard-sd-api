"""Standalone offline HTML dashboard orchestration and document assembly."""

from __future__ import annotations

import html
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from . import dashboard_content as content
from . import theme
from .analytics import AnalyticsBundle
from .charts.aging import aging_by_step_chart, workflow_aging_matrix_chart
from .charts.common import format_generated_at
from .charts.embed import FIGURE_ORDER, embed_figures, plot_div_id, validate_figure_inventory
from .charts.risk import age_idle_action_matrix_chart
from .charts.submissions import (
    staff_heatmap_scale_html,
    submitted_by_date_activity_views,
    submitted_by_workload_chart,
)
from .charts.trends import (
    TREND_KEYS,
    closed_by_month_trend,
    daily_closures_chart,
    line_chart,
    recent_closures_chart,
    trend_views,
    view_has_mtd,
)
from .charts.workload import bar_chart, workload_bar_chart
from .dashboard_assets import SCRIPT_ASSETS, ScriptRegistry
from .dashboard_components import (
    chart_category_list,
    daily_closures_legend,
    monthly_closures_legend,
    process_guide_html,
    staff_activity_controls_parts,
    status_mix_visual,
    trend_controls_parts,
    trend_meta_html,
    trend_view_summary,
)
from .dashboard_data import chart_data
from .dashboard_navigation import tab_bar
from .dashboard_sections import (
    age_idle_action_matrix_card,
    render_evaluation_types_section,
    render_observations_section,
    render_operations_section,
    render_overview_section,
    render_risk_section,
    render_staff_section,
    render_trends_section,
    step_role_legends,
)
from .dashboard_views import (
    StaffActivityView,
    StaffVolumeView,
    TimeSeriesView,
    prepare_evaluation_summary,
    prepare_observations,
    prepare_open_case_rows,
    prepare_staff_activity,
    prepare_staff_volume,
    prepare_time_series,
)

def _build_report_figures(
    analytics: AnalyticsBundle,
    *,
    chart_content: dict[str, content.ChartContent],
    backlog_days: float,
    volume_view: StaffVolumeView,
    series_view: TimeSeriesView,
    staff_activity_views: dict[str, go.Figure],
    staff_activity_default: str,
) -> dict[str, go.Figure]:
    """Construct the unprojected report figure mapping prior to inventory validation."""
    return {
        "overview_steps": bar_chart(
            analytics.chart_tables["in_the_works_by_step"],
            "step_name",
            "count",
            "Open cases by workflow step",
            content.CHART_LABELS.open_cases,
            dynamic_height=True,
            color_dimension="workflow_role",
            largest_first=True,
        ),
        "overview_completions": recent_closures_chart(
            analytics.chart_tables["daily_closures"],
            analytics.generated_at,
            height=theme.number("chart-height-overview-completions"),
            recent=series_view.recent_closures,
        ),
        "in_the_works_by_step": workload_bar_chart(
            analytics.chart_tables["in_the_works_by_step"],
            "step_name",
            "count",
            chart_content["in_the_works_by_step"].title,
            value_label=content.CHART_LABELS.open_cases,
            color_dimension="workflow_role",
        ),
        "aging_by_step": aging_by_step_chart(
            analytics.chart_tables["aging_by_step"],
            overall_age_days=analytics.snapshot_metrics["median_age_days"],
        ),
        "workflow_aging_matrix": workflow_aging_matrix_chart(
            analytics.chart_tables["workflow_aging_matrix"],
            backlog_age_days=backlog_days,
        ),
        "age_idle_action_matrix": age_idle_action_matrix_chart(
            analytics.chart_tables["age_idle_action_matrix"]
        ),
        "owner_workload": workload_bar_chart(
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
        "submitted_by_workload": submitted_by_workload_chart(
            analytics.chart_tables["submitted_by_workload"],
            staff_volume=volume_view,
        ),
        "submitted_by_date_activity": staff_activity_views[staff_activity_default],
        "backlog_trend": line_chart(
            series_view.daily_history,
            "backlog_count",
            chart_content["backlog_trend"].title,
            content.CHART_LABELS.backlog,
            line_color=theme.value("trend-backlog-line"),
            fill_color=theme.value("trend-backlog-fill"),
            preselected=True,
        ),
        "daily_closures": daily_closures_chart(
            analytics.chart_tables["daily_closures"]
        ),
        "closed_by_month": closed_by_month_trend(
            analytics.chart_tables["closed_by_month"]
        ),
        "age_trend": line_chart(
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
        "recent_closures": recent_closures_chart(
            analytics.chart_tables["daily_closures"],
            analytics.generated_at,
            recent=series_view.recent_closures,
        ),
    }


def _plot_components(
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
    *,
    df: pd.DataFrame | None = None,
    staff_volume: StaffVolumeView | None = None,
    staff_activity: StaffActivityView | None = None,
    time_series: TimeSeriesView | None = None,
    scripts: ScriptRegistry | None = None,
    plot_inventory: list[str] | None = None,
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
        submitted_by_date_activity_views(
            analytics.chart_tables["submitted_by_date_activity"],
            staff_activity=activity_view,
        )
    )
    figures = _build_report_figures(
        analytics,
        chart_content=chart_content,
        backlog_days=backlog_days,
        volume_view=volume_view,
        series_view=series_view,
        staff_activity_views=staff_activity_views,
        staff_activity_default=staff_activity_default,
    )
    # Validate the complete original mapping before projecting or looking up any keys.
    ordered_keys = validate_figure_inventory(figures, expected_order=FIGURE_ORDER)
    if plot_inventory is not None:
        plot_inventory.clear()
        plot_inventory.extend(plot_div_id(key) for key in ordered_keys)

    prepared_figures: dict[str, go.Figure] = {}
    controls_scripts: dict[str, str] = {}
    meta_htmls: dict[str, str] = {}
    header_controls: dict[str, str] = {}
    for key in ordered_keys:
        fig = figures[key]
        controls_script = ""
        meta_html = ""
        plot_id = plot_div_id(key)
        if key in TREND_KEYS:
            views = trend_views(fig, key)
            controls_html, controls_script = trend_controls_parts(
                views, key, analytics.presentation
            )
            if controls_html:
                header_controls[key] = controls_html
            fig = list(views.values())[1] if len(views) > 1 else fig
            if key != "recent_closures":
                summary_text = trend_view_summary(fig, key)
                legend_html = ""
                if key == "daily_closures" and fig.data:
                    legend_html = daily_closures_legend()
                elif key == "closed_by_month" and fig.data:
                    legend_html = monthly_closures_legend(view_has_mtd(fig, key))
                meta_html = trend_meta_html(plot_id, summary_text, legend_html)
        elif key == "submitted_by_date_activity":
            controls_html, controls_script = staff_activity_controls_parts(
                staff_activity_views,
                staff_activity_summaries,
                staff_activity_default,
                analytics.presentation,
            )
            if controls_html:
                header_controls[key] = controls_html
            if fig.data:
                meta_html = trend_meta_html(
                    plot_id,
                    staff_activity_summaries.get(staff_activity_default, ""),
                    staff_heatmap_scale_html(),
                )
        prepared_figures[key] = fig
        controls_scripts[key] = controls_script
        meta_htmls[key] = meta_html

    raw_divs = embed_figures(
        prepared_figures,
        scripts=scripts,
        expected_order=ordered_keys,
    )
    divs: dict[str, str] = {}
    data_history = series_view.daily_history
    for key in ordered_keys:
        fig = prepared_figures[key]
        div_html = raw_divs[key]
        controls_script = controls_scripts[key]
        meta_html = meta_htmls[key]
        if scripts is not None and controls_script:
            scripts.register_fragment(controls_script)
        if key == "age_idle_action_matrix" and fig.data:
            div_html = (
                '<div class="risk-chart-frame">'
                '<div class="risk-zoom-toolbar" id="risk-zoom-toolbar" hidden>'
                '<button type="button" id="toggle-risk-zoom" class="risk-zoom-button" '
                'aria-pressed="false" aria-controls="plot-age-idle-action-matrix">'
                '<svg class="risk-zoom-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
                '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M11 8v6M8 11h6"/>'
                "</svg>"
                '<span class="risk-zoom-label">Zoom chart</span>'
                "</button>"
                '<button type="button" id="reset-risk-zoom" class="risk-zoom-reset" '
                'hidden aria-controls="plot-age-idle-action-matrix">Reset view</button>'
                "</div>"
                '<div class="risk-plot-scroll" tabindex="0" '
                'role="region" aria-label="Risk plot; scroll horizontally on narrow screens">'
                + div_html
                + "</div>"
                + '<p class="action-matrix-scale">Square-root scale on both axes to separate recent cases</p>'
                + chart_category_list(fig, key)
                + "</div>"
            )
        if key in TREND_KEYS or key == "submitted_by_date_activity":
            div_html = (
                meta_html + '<div class="trend-plot">' + div_html + "</div>" + controls_script
            )
        title = (
            "Open cases by workflow step"
            if key == "overview_steps"
            else chart_content.get(key, chart_content["recent_closures"]).title
        )
        divs[key] = div_html + chart_data(
            key,
            title,
            analytics,
            data_history,
            fig,
            staff_volume=volume_view,
            staff_activity=activity_view,
            time_series=series_view,
        )

    divs["status_mix"] = status_mix_visual(analytics.chart_tables["status_mix"]) + chart_data(
        "status_mix", chart_content["status_mix"].title, analytics, data_history
    )
    return divs, header_controls


def render_dashboard(
    *,
    df: pd.DataFrame,
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
    owner_history: pd.DataFrame,
    output_path: Path,
) -> Path:
    """Render a standalone offline HTML dashboard."""
    del owner_history  # Retained in public signature for existing callers.
    output_path.parent.mkdir(parents=True, exist_ok=True)

    generated = format_generated_at(analytics.generated_at)
    staff_volume = prepare_staff_volume(analytics, df)
    staff_activity = prepare_staff_activity(
        analytics.chart_tables["submitted_by_date_activity"],
        staff_order=staff_volume.staff_order,
        generated_at=analytics.generated_at,
        total_report_cases=int(analytics.snapshot_metrics.get("total_records", 0)),
    )
    time_series = prepare_time_series(analytics, history)
    evaluation_view = prepare_evaluation_summary(
        analytics.chart_tables["evaluation_type_summary"]
    )
    observations_view = prepare_observations(
        analytics, staff_volume=staff_volume, df=df
    )
    open_case_rows = prepare_open_case_rows(
        analytics, staff_volume=staff_volume, df=df
    )

    scripts = ScriptRegistry()
    plot_inventory: list[str] = []
    divs, trend_controls = _plot_components(
        analytics,
        history,
        df=df,
        staff_volume=staff_volume,
        staff_activity=staff_activity,
        time_series=time_series,
        scripts=scripts,
        plot_inventory=plot_inventory,
    )
    open_case_data_script = scripts.register_json_script(
        "open-case-drilldown-data", [row.to_dict() for row in open_case_rows]
    )
    matrix_card = age_idle_action_matrix_card(
        divs["age_idle_action_matrix"],
        analytics.chart_tables["age_idle_action_matrix"],
        scripts=scripts,
    )
    plot_inventory_script = scripts.register_json_script(
        "dashboard-plot-inventory", plot_inventory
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
            plot_inventory_script,
            print_messages_script,
            *(scripts.register_script_asset(asset) for asset in SCRIPT_ASSETS),
        )
    )
    # Build CSP strictly from explicitly registered scripts before report tables render.
    policy = html.escape(scripts.policy(), quote=True)

    page_copy = content.PAGE
    sections = content.SECTION_CONTENT
    open_role_legend, aging_role_legend = step_role_legends(analytics)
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
    ordered_sections = "\n\n".join(
        (
            render_overview_section(
                analytics,
                divs,
                open_role_legend=open_role_legend,
                generated=generated,
            ),
            process_guide_html(analytics.presentation),
            render_operations_section(
                analytics,
                divs,
                staff_volume=staff_volume,
                open_role_legend=open_role_legend,
                aging_role_legend=aging_role_legend,
            ),
            render_risk_section(matrix_card),
            render_evaluation_types_section(
                analytics, evaluation_view=evaluation_view
            ),
            render_trends_section(
                analytics, divs, trend_controls, time_series=time_series
            ),
            render_staff_section(
                analytics,
                df,
                divs,
                trend_controls,
                staff_volume=staff_volume,
                staff_activity=staff_activity,
            ),
            render_observations_section(observations_view),
        )
    )

    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="{policy}">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>{html.escape(analytics.dashboard_title)}</title>
  <style>
{theme.STYLESHEET}
  </style>
</head>
<body id="dashboard-top">
  <header class="university-masthead">
    <span class="university-name">{html.escape(analytics.presentation.university_name)}</span>
    <span class="university-team">{html.escape(analytics.presentation.office_team)}</span>
  </header>
  {open_case_data_script}
  <main class="dashboard-shell">
    <div class="dashboard-tabs" id="dashboard-tabs">
    <div class="mobile-nav-bar" id="mobile-nav-bar" hidden>
      <button type="button" id="toggle-report-navigation" class="mobile-nav-trigger" aria-controls="report-navigation-drawer" aria-expanded="false" hidden>
        <span class="mobile-nav-hamburger" aria-hidden="true">
          <svg class="mobile-nav-icon" viewBox="0 0 24 24" focusable="false">
            <path d="M4 7h16M4 12h16M4 17h16"/>
          </svg>
        </span>
        <span class="mobile-nav-label-group">
          <span class="mobile-nav-kicker">Menu</span>
          <span id="current-report-section" class="mobile-nav-current">Dashboard Overview</span>
        </span>
        <svg class="mobile-nav-chevron" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
          <path d="m4.5 6 3.5 3.5L11.5 6"/>
        </svg>
      </button>
    </div>
    <div class="mobile-nav-backdrop" id="mobile-nav-backdrop" hidden></div>
    <aside class="dashboard-sidebar" id="report-navigation-drawer" aria-label="Report navigation">
      <div class="drawer-header" id="drawer-header" hidden>
        <span class="drawer-title">Sections</span>
        <button type="button" id="close-report-navigation" class="drawer-close-button" aria-label="Close navigation">
          <svg class="guide-close-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="m6 6 12 12M6 18 18 6"/>
          </svg>
        </button>
      </div>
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
{ordered_sections}
    <footer class="page-footer">
      <a class="jump-to-top" href="#dashboard-top">{html.escape(page_copy.jump_to_top)}</a>
    </footer>
    </div>
  </main>
  {application_scripts_html}
</body>
</html>
"""
    output_path.write_text(html_text, encoding="utf-8", newline="\n")
    return output_path
