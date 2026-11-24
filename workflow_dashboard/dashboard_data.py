"""Semantic data alternatives for the report's charts."""
import html

import pandas as pd

from .dashboard_content import COMMON
from .number_format import format_one_decimal


def data_disclosure(plot_id, title, headers, rows):
    """Rows contain display cells, a calendar year, and an optional category."""
    headings = ''.join(f'<th scope="col">{html.escape(h)}</th>' for h in headers)
    body = ''.join(
        f'<tr data-year="{html.escape(str(year), quote=True)}" data-category="{html.escape(str(category), quote=True)}">'
        + ''.join(f'<td>{html.escape(str(cell))}</td>' for cell in cells) + '</tr>'
        for cells, year, category in rows
    )
    table = (f'<table class="data-table chart-data-table"><caption>{html.escape(title)}</caption>'
             f'<thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table>') if rows else (
             f'<p>{html.escape(COMMON.empty_figure)}</p>')
    return (f'<details class="chart-data" data-chart-data="{html.escape(plot_id, quote=True)}">'
            f'<summary>View data<span class="sr-only"> for {html.escape(title)}</span></summary>'
            f'<div class="chart-data-scroll" role="region" aria-label="{html.escape(title, quote=True)} data" tabindex="0">'
            + table + '</div></details>')


def chart_data(key, title, analytics):
    categorical = {
        'overview_steps': ('in_the_works_by_step', 'step_name', 'Workflow step'),
        'in_the_works_by_step': ('in_the_works_by_step', 'step_name', 'Workflow step'),
        'status_mix': ('status_mix', 'status', 'Status'),
        'owner_workload': ('owner_workload', 'owner', 'Submitter'),
        'submitted_by_workload': ('submitted_by_workload', 'owner', 'Submitter'),
    }
    if key in categorical:
        source, column, heading = categorical[key]
        table = analytics.chart_tables[source]
        rows = [([str(row[column]), f"{int(row['count']):,}"], '', str(row[column]))
                for _, row in table.iterrows()]
        headers = [heading, 'Cases']
    elif key == 'aging_by_step':
        table = analytics.chart_tables[key]
        rows = [([str(row['step_name']), format_one_decimal(row['age_days'], suffix=' days',
                  missing=COMMON.insufficient_data),
                  f"{int(row['age_valid_count'])}/{int(row['age_total_count'])} valid"], '', str(row['step_name']))
                for _, row in table.iterrows()]
        headers = ['Workflow step', 'Median case-open age', 'Coverage']
    else:
        return ''
    return data_disclosure('plot-' + key.replace('_', '-'), title, headers, rows)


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
