"""Local observation lookup; printing always includes the full table."""
import html


def observation_controls(exceptions):
    if exceptions.empty:
        return ''
    reasons = sorted({reason for value in exceptions.exception_reasons for reason in value.split('; ')})
    options = ''.join(f'<option value="{html.escape(reason, quote=True)}">{html.escape(reason)}</option>' for reason in reasons)
    return ('<div class="observation-controls" id="observation-controls" hidden>'
            '<label>Search Package ID<input id="observation-search" type="search" autocomplete="off"></label>'
            '<div class="observation-filter"><label for="observation-reason">Observation reason</label><select id="observation-reason"><option value="">All reasons</option>'
            + options + '</select></div><button type="button" class="guide-button" id="observation-clear">Clear filters</button></div>'
            '<p id="observation-no-matches" class="empty-table" hidden>No observations match these filters.</p>')


OBSERVATION_SCRIPT = """
<script>
(() => {
  const controls = document.getElementById('observation-controls');
  if (!controls) return;
  const search = document.getElementById('observation-search');
  const reason = document.getElementById('observation-reason');
  const rows = [...document.querySelectorAll('.observation-table tbody tr')];
  const summary = document.querySelector('#problem-rows-table .table-summary');
  const empty = document.getElementById('observation-no-matches');
  const update = () => {
    const query = search.value.trim().toLowerCase();
    let count = 0;
    rows.forEach(row => {
      row.hidden = !row.dataset.packageId.toLowerCase().includes(query) ||
        (reason.value !== '' && !JSON.parse(row.dataset.reasons).includes(reason.value));
      if (!row.hidden) count++;
    });
    summary.textContent = `Showing ${count.toLocaleString()} of ${rows.length.toLocaleString()} case observations.`;
    empty.hidden = count !== 0;
  };
  search.addEventListener('input', update);
  reason.addEventListener('change', update);
  document.getElementById('observation-clear').addEventListener('click', () => {
    search.value = reason.value = ''; update(); search.focus({preventScroll: true});
  });
  controls.hidden = false;
})();
</script>
"""
