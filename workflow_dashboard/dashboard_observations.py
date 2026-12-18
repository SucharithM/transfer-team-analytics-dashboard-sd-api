"""Local observation lookup, triage, and sorting; printing always includes the full table."""
from collections import Counter
import html
import pandas as pd

from .analytics import canonical_submitter, submitter_display_map
from .dashboard_content import MISSING_SUBMITTER, status_display_label


FILTERS = (
    ('step_name', 'Workflow step', 'steps'),
    ('status', 'Status', 'statuses'),
    ('owner', 'Submitter', 'submitters'),
)


def observation_value(column, value, *, owner_display_names=None):
    if column == 'owner':
        return canonical_submitter(value, owner_display_names)
    if value is None or pd.isna(value) or not str(value).strip():
        return {'step_name': 'No step', 'status': 'No status'}.get(column, '')
    text = str(value).strip()
    if column == 'status':
        return status_display_label(text)
    return text


def format_reason_label(reason: str) -> str:
    """Format canonical reason text for crisp UI display without altering analytics data."""
    return str(reason).strip().replace('>=', '≥')


def observation_reason_kind(reason: str) -> str:
    """Classify an observation reason as data-integrity ('data') or timing ('timing')."""
    lower = str(reason).strip().casefold()
    if (
        lower.startswith(("missing ", "unusable ", "conflicting "))
        or "after report" in lower
        or "before case" in lower
    ):
        return 'data'
    return 'timing'


def observation_triage(exceptions: pd.DataFrame) -> str:
    if exceptions.empty or 'exception_reasons' not in exceptions.columns:
        return ''
    counts: Counter[str] = Counter()
    for value in exceptions['exception_reasons'].dropna():
        for reason in str(value).split('; '):
            cleaned = reason.strip()
            if cleaned:
                counts[cleaned] += 1
    if not counts:
        return ''
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
    total = len(exceptions)
    buttons = [
        '<button type="button" class="observation-triage-button" data-reason-filter="" aria-pressed="true">'
        '<span class="observation-triage-label">All observations</span>'
        f'<span class="observation-triage-count">{total:,}</span>'
        '</button>'
    ]
    for reason, count in ordered:
        kind = observation_reason_kind(reason)
        label = html.escape(format_reason_label(reason))
        canonical = html.escape(reason, quote=True)
        buttons.append(
            f'<button type="button" class="observation-triage-button" data-reason-filter="{canonical}" '
            f'data-reason-kind="{kind}" aria-pressed="false">'
            '<span class="observation-triage-dot" aria-hidden="true"></span>'
            f'<span class="observation-triage-label">{label}</span>'
            f'<span class="observation-triage-count">{count:,}</span>'
            '</button>'
        )
    note = (
        '<p class="observation-triage-note">Cases can match more than one reason</p>'
        if len(ordered) > 1
        else ''
    )
    return (
        '<div class="observation-triage" id="observation-triage" hidden>'
        '<div class="observation-triage-group" role="group" aria-label="Filter by observation reason">'
        + ''.join(buttons)
        + '</div>'
        + note
        + '</div>'
    )


def observation_controls(
    exceptions: pd.DataFrame,
    *,
    owner_display_names: dict[str, str] | None = None,
) -> str:
    if exceptions.empty:
        return ''
    owner_names = (
        owner_display_names
        if owner_display_names is not None
        else submitter_display_map(exceptions)
    )

    def select(column, label, values, all_label):
        sort_key = (
            (lambda value: (value == MISSING_SUBMITTER, value.casefold()))
            if column == 'owner'
            else str.casefold
        )
        options = ''.join(
            f'<option value="{html.escape(value, quote=True)}">{html.escape(value)}</option>'
            for value in sorted(set(values), key=sort_key)
        )
        return (
            f'<div class="observation-filter">'
            f'<label for="observation-{column}">{label}</label>'
            f'<select id="observation-{column}"><option value="">{all_label}</option>{options}</select>'
            f'</div>'
        )

    filters = ''
    for column, label, plural in FILTERS:
        values = exceptions[column] if column in exceptions else [None]
        filters += select(
            column,
            label,
            [observation_value(column, value, owner_display_names=owner_names) for value in values],
            f'All {plural}',
        )

    search_field = (
        '<div class="observation-filter observation-search-field">'
        '<label for="observation-search">Search</label>'
        '<div class="observation-search-wrap">'
        '<svg class="observation-search-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
        '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>'
        '<input id="observation-search" type="search" placeholder="Package ID or item label" autocomplete="off">'
        '</div></div>'
    )
    triage = observation_triage(exceptions)
    return (
        triage
        + '<div class="observation-controls" id="observation-controls" hidden>'
        + search_field
        + filters
        + '<button type="button" class="observation-clear-button" id="observation-clear" disabled>Clear filters</button>'
        + '</div>'
        + '<p id="observation-no-matches" class="empty-table" hidden>No observations match these filters</p>'
    )


OBSERVATION_SCRIPT = """
<script>
(() => {
  const container = document.getElementById('problem-rows-table');
  const controls = document.getElementById('observation-controls');
  if (!container || !controls) return;
  const triage = document.getElementById('observation-triage');
  const triageButtons = triage ? Array.from(triage.querySelectorAll('[data-reason-filter]')) : [];
  const search = document.getElementById('observation-search');
  const clearButton = document.getElementById('observation-clear');
  const filters = ['step_name', 'status', 'owner'].map(field => [field, document.getElementById('observation-' + field)]);
  const table = container.querySelector('.observation-table');
  const tbody = table && table.querySelector('tbody');
  const allRows = tbody ? Array.from(tbody.querySelectorAll('tr')) : [];
  const sortButtons = table ? Array.from(table.querySelectorAll('.table-sort-button')) : [];
  const summary = container.querySelector('.table-summary');
  if (summary) summary.setAttribute('aria-live', 'polite');
  const empty = document.getElementById('observation-no-matches');
  let activeReason = '';

  const syncTriageButtons = () => {
    triageButtons.forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.reasonFilter === activeReason));
    });
  };

  const update = () => {
    const query = search ? search.value.trim().toLowerCase() : '';
    let count = 0;
    allRows.forEach(row => {
      const packageId = (row.dataset.packageId || '').toLowerCase();
      const itemLabel = (row.dataset.itemLabel || '').toLowerCase();
      const matchesQuery = query === '' || packageId.includes(query) || itemLabel.includes(query);
      const matchesReason = activeReason === '' || JSON.parse(row.dataset.reasons || '[]').includes(activeReason);
      const matchesSelects = !filters.some(([field, control]) => control && control.value !== '' && row.getAttribute('data-' + field) !== control.value);
      const visible = matchesQuery && matchesReason && matchesSelects;
      row.hidden = !visible;
      if (visible) count++;
    });
    if (summary) summary.textContent = `Showing ${count.toLocaleString()} of ${allRows.length.toLocaleString()} observations`;
    if (empty) empty.hidden = count !== 0;
    if (clearButton) {
      const hasActive = query !== '' || activeReason !== '' || filters.some(([, control]) => control && control.value !== '');
      clearButton.disabled = !hasActive;
    }
  };

  triageButtons.forEach(button => {
    button.addEventListener('click', () => {
      const target = button.dataset.reasonFilter || '';
      activeReason = target !== '' && activeReason === target ? '' : target;
      syncTriageButtons();
      update();
    });
  });

  const clearFilters = (focusSearch = false) => {
    if (search) search.value = '';
    activeReason = '';
    filters.forEach(([, control]) => { if (control) control.value = ''; });
    syncTriageButtons();
    update();
    if (focusSearch && search) search.focus({preventScroll: true});
  };

  if (search) search.addEventListener('input', update);
  controls.querySelectorAll('select').forEach(control => control.addEventListener('change', update));
  if (clearButton) {
    clearButton.addEventListener('click', () => clearFilters(true));
  }
  document.querySelectorAll('[data-reset-observations="true"]').forEach(trigger => {
    trigger.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      clearFilters(false);
    });
  });

  const compareTieBreak = (left, right) => {
    const leftAge = left.getAttribute('data-sort-age-days') || '';
    const rightAge = right.getAttribute('data-sort-age-days') || '';
    if (leftAge !== rightAge) {
      if (leftAge === '') return 1;
      if (rightAge === '') return -1;
      const ageDiff = Number(rightAge) - Number(leftAge);
      if (ageDiff !== 0) return ageDiff;
    }
    return (left.getAttribute('data-sort-record-id') || '').localeCompare(
      right.getAttribute('data-sort-record-id') || ''
    );
  };

  const sortTable = (key, type, direction) => {
    if (!tbody) return;
    const attr = 'data-sort-' + key;
    allRows.sort((left, right) => {
      const rawLeft = left.getAttribute(attr) || '';
      const rawRight = right.getAttribute(attr) || '';
      const leftMissing = rawLeft === '';
      const rightMissing = rawRight === '';
      if (leftMissing && rightMissing) return compareTieBreak(left, right);
      if (leftMissing) return 1;
      if (rightMissing) return -1;
      let diff;
      if (type === 'number') {
        diff = Number(rawLeft) - Number(rawRight);
      } else {
        diff = rawLeft.localeCompare(rawRight, undefined, { numeric: true, sensitivity: 'base' });
      }
      if (diff !== 0) return direction === 'ascending' ? diff : -diff;
      return compareTieBreak(left, right);
    });
    const fragment = document.createDocumentFragment();
    allRows.forEach(row => fragment.appendChild(row));
    tbody.appendChild(fragment);
    sortButtons.forEach(button => {
      const header = button.closest('th');
      if (!header) return;
      header.setAttribute('aria-sort', button.dataset.sortKey === key ? direction : 'none');
    });
  };

  sortButtons.forEach(button => {
    button.addEventListener('click', () => {
      const header = button.closest('th');
      const current = header ? header.getAttribute('aria-sort') : 'none';
      const key = button.dataset.sortKey;
      const type = button.dataset.sortType;
      const next = current === 'none'
        ? (type === 'number' ? 'descending' : 'ascending')
        : (current === 'descending' ? 'ascending' : 'descending');
      sortTable(key, type, next);
    });
  });

  if (triage) triage.hidden = false;
  controls.hidden = false;
  container.classList.add('observations-ready');
  const scroller = container.querySelector('.table-scroll');
  const syncScrollState = () => {
    if (!scroller) return;
    scroller.classList.toggle('is-scrolled-x', scroller.scrollLeft > 0);
  };
  if (scroller) {
    scroller.addEventListener('scroll', syncScrollState, { passive: true });
    window.addEventListener('resize', syncScrollState, { passive: true });
    syncScrollState();
  }
  syncTriageButtons();
  update();
})();
</script>
"""
