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
