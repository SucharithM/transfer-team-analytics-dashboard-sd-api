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
