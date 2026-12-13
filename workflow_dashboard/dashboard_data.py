"""Semantic data alternatives for the report's charts."""
import html

import pandas as pd

from .dashboard_content import COMMON
from .number_format import format_one_decimal
from .time_utils import dashboard_timestamp


def data_disclosure(plot_id, title, headers, rows, *, numeric_columns=()):
    """Rows contain display cells, a calendar year, and an optional category."""
    headings = ''.join(f'<th scope="col">{html.escape(h)}</th>' for h in headers)
    body = ''.join(
        f'<tr data-year="{html.escape(str(year), quote=True)}" data-category="{html.escape(str(category), quote=True)}">'
        + ''.join(f'<td>{html.escape(str(cell))}</td>' for cell in cells) + '</tr>'
        for cells, year, category in rows
    )
    table_classes = " ".join(
        ["data-table", "chart-data-table", *(f"num-col-{idx + 1}" for idx in numeric_columns)]
    )
    table = (f'<table class="{table_classes}"><caption>{html.escape(title)}</caption>'
             f'<thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table>') if rows else (
             f'<p>{html.escape(COMMON.empty_figure)}</p>')
    return (f'<details class="chart-data" data-chart-data="{html.escape(plot_id, quote=True)}">'
            f'<summary>View data<span class="sr-only"> for {html.escape(title)}</span></summary>'
            f'<div class="chart-data-scroll" role="region" aria-label="{html.escape(title, quote=True)} data" tabindex="0">'
            + table + '</div></details>')


def chart_data(key, title, analytics, history=None, fig=None):
    categorical = {
        'overview_steps': ('in_the_works_by_step', 'step_name', 'Workflow step'),
        'in_the_works_by_step': ('in_the_works_by_step', 'step_name', 'Workflow step'),
        'status_mix': ('status_mix', 'status', 'Status'),
        'owner_workload': ('owner_workload', 'owner', 'Submitter'),
        'submitted_by_workload': ('submitted_by_workload', 'owner', 'Submitter'),
    }
    numeric_columns: tuple[int, ...] = ()
    if key in categorical:
        source, column, heading = categorical[key]
        table = analytics.chart_tables[source]
        rows = [([str(row[column]), f"{int(row['count']):,}"], '', str(row[column]))
                for _, row in table.iterrows()]
        headers = [heading, 'Cases']
        numeric_columns = (1,)
    elif key == 'aging_by_step':
        table = analytics.chart_tables[key]
        rows = [([str(row['step_name']), format_one_decimal(row['age_days'], suffix=' days',
                  missing=COMMON.insufficient_data),
                  f"{int(row['age_valid_count'])}/{int(row['age_total_count'])} valid"], '', str(row['step_name']))
                for _, row in table.iterrows()]
        headers = ['Workflow step', 'Median case-open age', 'Coverage']
        numeric_columns = (1, 2)
    elif key == 'closed_by_month':
        rows = [([row['closed_month_label'], f"{int(row['closed_count']):,}",
                  format_one_decimal(row['median_completion_days'], suffix=' days', missing=COMMON.insufficient_data),
                  f"{int(row['completion_valid_count'])}/{int(row['completion_total_count'])} valid"],
                  str(row['closed_month'])[:4], '') for _, row in analytics.chart_tables[key].iterrows()]
        headers = ['Estimated completion month', 'Completed cases', 'Median completion time', 'Coverage']
        numeric_columns = (1, 2, 3)
    elif key == 'daily_closures':
        rows = [([pd.Timestamp(row['closed_date']).strftime('%Y-%m-%d'), f"{int(row['closed_count']):,}",
                  format_one_decimal(row['rolling_7_day_avg'], missing=COMMON.insufficient_data)],
                  str(pd.Timestamp(row['closed_date']).year), '') for _, row in analytics.chart_tables[key].iterrows()]
        headers = ['Estimated completion date', 'Completed cases', '7-day average']
        numeric_columns = (1, 2)
    elif key in ('recent_closures', 'overview_completions'):
        rows = [([pd.Timestamp(date).strftime('%Y-%m-%d'), f'{int(value):,}'], '', '')
                for date, value in zip(fig.data[0].x, fig.data[0].y)] if fig.data else []
        headers = ['Date', 'Completed cases']
        numeric_columns = (1,)
    elif key in ('backlog_trend', 'age_trend'):
        column = 'backlog_count' if key == 'backlog_trend' else 'median_age_days'
        headers = ['Date', 'Backlog cases' if key == 'backlog_trend' else 'Median case-open age']
        has_coverage = key == 'age_trend' and {'age_valid_count', 'age_total_count'}.issubset(history.columns)
        if has_coverage:
            headers.append('Coverage')
        numeric_columns = (1, 2) if has_coverage else (1,)
        rows = []
        for _, row in history.iterrows():
            date = dashboard_timestamp(row['generated_at'])
            value = row.get(column)
            display = (format_one_decimal(value, suffix=' days', missing=COMMON.insufficient_data)
                       if key == 'age_trend' else (COMMON.insufficient_data if pd.isna(value) else f'{int(value):,}'))
            cells = [date.strftime('%Y-%m-%d'), display]
            if has_coverage:
                cells.append(f"{int(row['age_valid_count'])}/{int(row['age_total_count'])} valid")
            rows.append((cells, str(date.year), ''))
    elif key == 'workflow_aging_matrix':
        rows = [([row['step_name'], row['aging_band'], f"{int(row['count']):,}",
                  f"{int(row['step_total']):,}", f"{int(row['excluded_age_count']):,}"], '', '')
                for _, row in analytics.chart_tables[key].iterrows()]
        headers = ['Workflow step', 'Aging band', 'Open cases', 'Step total', 'Excluded age']
        numeric_columns = (2, 3, 4)
    elif key == 'submitted_by_date_activity':
        rows = [([str(row['submitted_date']), row['owner'], f"{int(row['count']):,}"], '', '')
                for _, row in analytics.chart_tables[key].iterrows()]
        headers = ['Submission date', 'Submitter', 'Cases']
        numeric_columns = (2,)
    else:
        return ''
    return data_disclosure(
        'plot-' + key.replace('_', '-'),
        title,
        headers,
        rows,
        numeric_columns=numeric_columns,
    )


DATA_SCRIPT = """
<script>
(() => {
  const update = disclosure => {
    const plot = document.getElementById(disclosure.dataset.chartData);
    const card = plot.closest('.chart-container');
    const year = card.querySelector('[data-trend-year][aria-pressed="true"]')?.dataset.trendYear || 'all';
    const hidden = new Set([...card.querySelectorAll('.category-toggle[aria-pressed="false"] .category-name')]
      .map(label => label.textContent));
    disclosure.querySelectorAll('tbody tr').forEach(row => {
      row.hidden = (year !== 'all' && row.dataset.year !== year) || hidden.has(row.dataset.category);
    });
  };
  document.querySelectorAll('[data-chart-data]').forEach(update);
  document.addEventListener('dashboard-chart-data-change', event => {
    document.querySelectorAll('[data-chart-data]').forEach(disclosure => {
      if (disclosure.dataset.chartData === event.detail) update(disclosure);
    });
  });
})();
</script>
"""
