"""Local observation lookup; printing always includes the full table."""
import html
import pandas as pd

from .dashboard_content import MISSING_SUBMITTER, status_display_label


FILTERS = (('step_name', 'Workflow Step', 'steps'), ('status', 'Status', 'statuses'), ('owner', 'Submitter', 'submitters'))


def observation_value(column, value):
    if value is None or pd.isna(value) or not str(value).strip():
        return {'step_name': 'No step', 'status': 'No status', 'owner': MISSING_SUBMITTER}.get(column, '')
    text = str(value).strip()
    if column == 'status':
        return status_display_label(text)
    return text


def observation_controls(exceptions):
    if exceptions.empty:
        return ''
    def select(column, label, values, all_label):
        options = ''.join(f'<option value="{html.escape(value, quote=True)}">{html.escape(value)}</option>' for value in sorted(set(values), key=str.casefold))
        return f'<div class="observation-filter"><label for="observation-{column}">{label}</label><select id="observation-{column}"><option value="">{all_label}</option>{options}</select></div>'
    reasons = [reason for value in exceptions.exception_reasons for reason in value.split('; ')]
    filters = select('reason', 'Observation reason', reasons, 'All reasons')
    for column, label, plural in FILTERS:
        values = exceptions[column] if column in exceptions else [None]
        filters += select(column, label, [observation_value(column, value) for value in values], f'All {plural}')
    return ('<div class="observation-controls" id="observation-controls" hidden>'
            '<label>Search Package ID or Item Label<input id="observation-search" type="search" autocomplete="off"></label>'
            + filters + '<button type="button" class="guide-button" id="observation-clear">Clear filters</button></div>'
            '<p id="observation-no-matches" class="empty-table" hidden>No observations match these filters.</p>')


OBSERVATION_SCRIPT = """
<script>
(() => {
  const controls = document.getElementById('observation-controls');
  if (!controls) return;
  const search = document.getElementById('observation-search');
  const reason = document.getElementById('observation-reason');
  const filters = ['step_name', 'status', 'owner'].map(field => [field, document.getElementById('observation-' + field)]);
  const rows = [...document.querySelectorAll('.observation-table tbody tr')];
  const summary = document.querySelector('#problem-rows-table .table-summary');
  summary.setAttribute('aria-live', 'polite');
  const empty = document.getElementById('observation-no-matches');
  const update = () => {
    const query = search.value.trim().toLowerCase();
    let count = 0;
    rows.forEach(row => {
      row.hidden = !(row.dataset.packageId.toLowerCase().includes(query) || row.dataset.itemLabel.toLowerCase().includes(query)) ||
        (reason.value !== '' && !JSON.parse(row.dataset.reasons).includes(reason.value)) ||
        filters.some(([field, control]) => control.value !== '' && row.getAttribute('data-' + field) !== control.value);
      if (!row.hidden) count++;
    });
    summary.textContent = `Showing ${count.toLocaleString()} of ${rows.length.toLocaleString()} case observations.`;
    empty.hidden = count !== 0;
  };
  search.addEventListener('input', update);
  controls.querySelectorAll('select').forEach(control => control.addEventListener('change', update));
  document.getElementById('observation-clear').addEventListener('click', () => {
    search.value = reason.value = ''; filters.forEach(([, control]) => control.value = '');
    update(); search.focus({preventScroll: true});
  });
  controls.hidden = false;
})();
</script>
"""
