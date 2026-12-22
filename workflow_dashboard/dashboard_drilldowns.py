"""Shared open-case drilldown table markup for Evaluation Types and Submission Activity."""

from __future__ import annotations

import html

from . import dashboard_content as content


def open_case_drilldown_section(
    *,
    section_id: str,
    extra_class: str,
    default_title: str,
    filter_attr: str,
    backlog_days: str,
) -> str:
    """Render the shared six-column open-case drilldown section."""
    safe_id = html.escape(section_id, quote=True)
    safe_class = html.escape(extra_class, quote=True)
    safe_filter_attr = html.escape(filter_attr, quote=True)
    safe_backlog_days = html.escape(backlog_days, quote=True)
    return f"""        <section class="action-matrix-drilldown {safe_class}" id="{safe_id}"
                 data-backlog-days="{safe_backlog_days}"
                 aria-labelledby="{safe_id}-title" hidden>
          <div class="action-drilldown-heading">
            <div>
              <h3 id="{safe_id}-title">{html.escape(default_title)}</h3>
              <p id="{safe_id}-summary" aria-live="polite"></p>
            </div>
            <div class="eval-drilldown-actions">
              <div class="eval-drilldown-filters" role="group" aria-label="Filter open cases">
                <button type="button" class="eval-filter-button" {safe_filter_attr}="all" aria-pressed="true">All open</button>
                <button type="button" class="eval-filter-button" {safe_filter_attr}="backlog" aria-pressed="false">Backlog (&gt;{html.escape(backlog_days)} days)</button>
              </div>
              <button type="button" class="action-drilldown-clear" id="{safe_id}-clear">
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="m6 6 12 12M6 18 18 6"/>
                </svg>
                <span>Close</span>
              </button>
            </div>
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
              <tbody id="{safe_id}-rows"></tbody>
            </table>
          </div>
        </section>"""
