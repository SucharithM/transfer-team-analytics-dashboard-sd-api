"""Semantic data alternatives for the report's charts."""
import html

import pandas as pd

from .dashboard_content import COMMON, MISSING_SUBMITTER
from .number_format import format_one_decimal
from .time_utils import dashboard_timestamp


def data_disclosure(plot_id, title, headers, rows, *, numeric_columns=()):
    """Rows contain display cells, a calendar year, an optional category, and optional period kind."""
    headings = ''.join(f'<th scope="col">{html.escape(h)}</th>' for h in headers)
    body_rows = []
    for entry in rows:
        if len(entry) == 4:
            cells, year, category, period_kind = entry
        else:
            cells, year, category = entry
            period_kind = ''
        period_attr = (
            f' data-period-kind="{html.escape(str(period_kind), quote=True)}"'
            if period_kind
            else ''
        )
        body_rows.append(
            f'<tr data-year="{html.escape(str(year), quote=True)}" '
            f'data-category="{html.escape(str(category), quote=True)}"{period_attr}>'
            + ''.join(f'<td>{html.escape(str(cell))}</td>' for cell in cells) + '</tr>'
        )
    body = ''.join(body_rows)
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
    }
    numeric_columns: tuple[int, ...] = ()
    if key in categorical:
        source, column, heading = categorical[key]
        table = analytics.chart_tables[source]
        if key == 'owner_workload' and not table.empty:
            ordered = table.copy()
            ordered['count'] = pd.to_numeric(ordered['count'], errors='coerce').fillna(0).astype(int)
            ordered['_is_missing'] = ordered[column].astype(str).eq(MISSING_SUBMITTER)
            ordered['_sort_label'] = ordered[column].astype(str).str.casefold()
            table = ordered.sort_values(
                ['_is_missing', 'count', '_sort_label'],
                ascending=[True, False, True],
                kind='stable',
            )
        rows = [([str(row[column]), f"{int(row['count']):,}"], '', str(row[column]))
                for _, row in table.iterrows()]
        headers = [heading, 'Cases']
        numeric_columns = (1,)
    elif key == 'submitted_by_workload':
        table = analytics.chart_tables['submitted_by_workload']
        open_table = analytics.chart_tables.get('owner_workload', pd.DataFrame(columns=['owner', 'count']))
        open_map = (
            dict(zip(open_table['owner'].astype(str), pd.to_numeric(open_table['count'], errors='coerce').fillna(0).astype(int)))
            if not open_table.empty and {'owner', 'count'}.issubset(open_table.columns)
            else {}
        )
        ordered = table.copy()
        if not ordered.empty:
            ordered['count'] = pd.to_numeric(ordered['count'], errors='coerce').fillna(0).astype(int)
            ordered['_is_missing'] = ordered['owner'].astype(str).eq(MISSING_SUBMITTER)
            ordered['_sort_label'] = ordered['owner'].astype(str).str.casefold()
            ordered = ordered.sort_values(
                ['_is_missing', 'count', '_sort_label'],
                ascending=[True, False, True],
                kind='stable',
            )
        total_all = int(ordered['count'].sum()) if not ordered.empty else 0
        rows = []
        for _, row in ordered.iterrows():
            owner = str(row['owner'])
            total = int(row['count'])
            open_count = int(open_map.get(owner, 0))
            completed = max(0, total - open_count)
            share = f"{(total / total_all if total_all else 0):.1%}"
            rows.append(([owner, f"{total:,}", f"{open_count:,}", f"{completed:,}", share], '', owner))
        headers = ['Submitter', 'Total cases', 'Open', 'Completed', 'Share']
        numeric_columns = (1, 2, 3, 4)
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
        table = analytics.chart_tables[key]
        rows = []
        if not table.empty and {'submitted_date', 'owner', 'count'}.issubset(table.columns):
            frame = table.copy()
            frame['count'] = pd.to_numeric(frame['count'], errors='coerce').fillna(0).astype(int)
            frame = frame.loc[frame['count'].gt(0)].copy()
            if not frame.empty:
                frame['_date'] = pd.to_datetime(frame['submitted_date'], errors='coerce').dt.normalize()
                frame = frame.dropna(subset=['_date'])
                if not frame.empty:
                    frame['_month'] = frame['_date'].dt.to_period('M')
                    monthly = (
                        frame.groupby(['_month', 'owner'], as_index=False)['count']
                        .sum()
                    )
                    monthly['_is_missing'] = monthly['owner'].astype(str).eq(MISSING_SUBMITTER)
                    monthly['_sort_label'] = monthly['owner'].astype(str).str.casefold()
                    monthly = monthly.sort_values(
                        ['_month', '_is_missing', 'count', '_sort_label'],
                        ascending=[True, True, False, True],
                        kind='stable',
                    )
                    for _, row in monthly.iterrows():
                        month_ts = row['_month'].to_timestamp()
                        rows.append((
                            [month_ts.strftime('%b %Y'), str(row['owner']), f"{int(row['count']):,}"],
                            str(month_ts.year),
                            str(row['owner']),
                            'monthly',
                        ))
                    end_date = dashboard_timestamp(analytics.generated_at).tz_localize(None).normalize()
                    start_date = end_date - pd.Timedelta(days=29)
                    recent = frame.loc[frame['_date'].ge(start_date) & frame['_date'].le(end_date)].copy()
                    recent['_is_missing'] = recent['owner'].astype(str).eq(MISSING_SUBMITTER)
                    recent['_sort_label'] = recent['owner'].astype(str).str.casefold()
                    recent = recent.sort_values(
                        ['_date', '_is_missing', 'count', '_sort_label'],
                        ascending=[True, True, False, True],
                        kind='stable',
                    )
                    for _, row in recent.iterrows():
                        rows.append((
                            [row['_date'].strftime('%Y-%m-%d'), str(row['owner']), f"{int(row['count']):,}"],
                            'recent_30d',
                            str(row['owner']),
                            'recent_30d',
                        ))
        headers = ['Period', 'Submitter', 'Cases']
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
      const periodKind = row.dataset.periodKind || '';
      let matchesPeriod;
      if (year === 'recent_30d') {
        matchesPeriod = periodKind === 'recent_30d' || row.dataset.year === 'recent_30d';
      } else if (year === 'all') {
        matchesPeriod = periodKind !== 'recent_30d';
      } else {
        matchesPeriod = row.dataset.year === year && periodKind !== 'recent_30d';
      }
      row.hidden = !matchesPeriod || hidden.has(row.dataset.category);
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
