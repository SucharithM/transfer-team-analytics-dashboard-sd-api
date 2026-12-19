(() => {
  const pending = new Set();
  const applyMinWidth = (plot, minWidth) => {
    const prev = plot.dataset.minWidth || '';
    if (typeof minWidth === 'number' && minWidth > 720) {
      const next = String(minWidth);
      plot.dataset.minWidth = next;
      plot.style.setProperty('--plot-min-width', next + 'px');
      return prev !== next;
    }
    delete plot.dataset.minWidth;
    plot.style.removeProperty('--plot-min-width');
    return prev !== '';
  };
  document.querySelectorAll('.trend-year-controls button[aria-pressed="true"]').forEach(button => {
    const plot = document.getElementById(button.getAttribute('aria-controls'));
    const script = plot && document.getElementById(plot.id + '-years');
    if (!plot || !script) return;
    const views = JSON.parse(script.textContent);
    const view = views[button.dataset.trendYear];
    if (view && typeof view.minWidth === 'number' && applyMinWidth(plot, view.minWidth)) {
      if (plot._fullLayout) Plotly.Plots.resize(plot).catch(() => {});
    }
  });
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-trend-year]');
    if (!button || button.getAttribute('aria-pressed') === 'true') return;
    const group = button.closest('.trend-year-controls');
    if (group.getAttribute('aria-busy') === 'true') return;
    const plot = document.getElementById(button.getAttribute('aria-controls'));
    const card = plot.closest('.chart-container');
    const views = JSON.parse(document.getElementById(plot.id + '-years').textContent);
    const view = views[button.dataset.trendYear];
    group.setAttribute('aria-busy', 'true');
    plot.dataset.pdfReady = 'false';
    const minWidthChanged = applyMinWidth(plot, view.minWidth);
    const update = Plotly.react(plot, view.data, view.layout, plot._context)
      .then(() => (minWidthChanged ? Plotly.Plots.resize(plot) : undefined))
      .then(() => {
      group.querySelectorAll('button').forEach(item =>
        item.setAttribute('aria-pressed', String(item === button)));
      group.querySelector('[role="status"]').textContent = '';
      if (card) {
        const summary = card.querySelector('[data-trend-summary]');
        if (summary && typeof view.summary === 'string') {
          summary.textContent = view.summary;
        }
        const mtdLegend = card.querySelector('[data-trend-mtd-legend]');
        if (mtdLegend) {
          mtdLegend.hidden = !view.hasMtd;
        }
      }
    }).catch(() => {
      group.querySelector('[role="status"]').textContent = 'Unable to change year. Try again.';
    }).finally(() => {
      group.removeAttribute('aria-busy');
      plot.dataset.pdfReady = 'true';
      document.dispatchEvent(new Event('dashboard-chart-ready'));
      pending.delete(update);
      document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', {detail: plot.id}));
    });
    pending.add(update);
  });
  document.addEventListener('dashboard-prepare-print', event => {
    event.detail.pending.push(Promise.all(Array.from(pending)));
  });
})();
