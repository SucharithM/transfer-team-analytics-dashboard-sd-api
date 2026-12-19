(() => {
  const pending = new Set();
  const confirmedPeriod = new Map();
  const attemptToken = new Map();

  const readViews = plot => {
    const script = plot && document.getElementById(plot.id + '-years');
    return script ? JSON.parse(script.textContent) : null;
  };

  const captureWidthState = plot => ({
    hasAttr: Object.prototype.hasOwnProperty.call(plot.dataset, 'minWidth'),
    attr: plot.dataset.minWidth || '',
    css: plot.style.getPropertyValue('--plot-min-width'),
  });

  const restoreWidthState = (plot, prev) => {
    if (prev.hasAttr && prev.attr) {
      plot.dataset.minWidth = prev.attr;
    } else {
      delete plot.dataset.minWidth;
    }
    if (prev.css) {
      plot.style.setProperty('--plot-min-width', prev.css);
    } else {
      plot.style.removeProperty('--plot-min-width');
    }
  };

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

  const hasUsableGeometry = plot => Boolean(
    plot &&
    plot._fullLayout &&
    Number.isFinite(plot._fullLayout.width) &&
    plot._fullLayout.width > 0 &&
    Number.isFinite(plot._fullLayout.height) &&
    plot._fullLayout.height > 0 &&
    (!plot.getClientRects().length || plot.clientWidth > 0)
  );

  const findGroupForPlot = plotId => {
    const button = document.querySelector(`.trend-year-controls button[aria-controls="${plotId}"]`);
    return button ? button.closest('.trend-year-controls') : null;
  };

  const applyCommittedUI = (plot, group, button, view, periodKey) => {
    const card = plot.closest('.chart-container');
    group.querySelectorAll('button').forEach(item =>
      item.setAttribute('aria-pressed', String(item === button)));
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
    confirmedPeriod.set(plot.id, periodKey);
    plot.dataset.confirmedPeriod = periodKey;
    document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', { detail: plot.id }));
  };

  const retryDirtyLayout = async (plot, group) => {
    if (!plot || plot.dataset.layoutDirty !== 'true' || plot.dataset.periodError === 'true') return;
    if (group && group.getAttribute('aria-busy') === 'true') return;
    const token = attemptToken.get(plot.id) || 0;
    const statusEl = group ? group.querySelector('[role="status"]') : null;
    try {
      await Promise.resolve().then(() => Plotly.Plots.resize(plot));
    } catch (err) {
      if ((attemptToken.get(plot.id) || 0) === token) {
        plot.dataset.layoutDirty = 'true';
        plot.dataset.pdfReady = 'false';
        if (statusEl) statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
      }
      throw err;
    }
    if ((attemptToken.get(plot.id) || 0) !== token) return;
    if (!hasUsableGeometry(plot)) {
      plot.dataset.layoutDirty = 'true';
      plot.dataset.pdfReady = 'false';
      if (statusEl) statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
      throw new Error('Unusable chart geometry after resize');
    }
    delete plot.dataset.layoutDirty;
    plot.dataset.pdfReady = 'true';
    if (statusEl) statusEl.textContent = '';
    document.dispatchEvent(new Event('dashboard-chart-ready'));
  };

  document.querySelectorAll('.trend-year-controls button[aria-pressed="true"]').forEach(button => {
    const plot = document.getElementById(button.getAttribute('aria-controls'));
    const views = readViews(plot);
    if (!plot || !views) return;
    const initialKey = button.dataset.trendYear;
    confirmedPeriod.set(plot.id, initialKey);
    plot.dataset.confirmedPeriod = initialKey;
    const view = views[initialKey];
    if (view && typeof view.minWidth === 'number' && applyMinWidth(plot, view.minWidth)) {
      if (plot._fullLayout) {
        Promise.resolve()
          .then(() => Plotly.Plots.resize(plot))
          .catch(() => {
            plot.dataset.layoutDirty = 'true';
            plot.dataset.pdfReady = 'false';
          });
      }
    }
  });

  document.addEventListener('dashboard-panel-change', () => {
    window.requestAnimationFrame(() => {
      document.querySelectorAll('[data-layout-dirty="true"]').forEach(plot => {
        if (plot.getClientRects().length) {
          retryDirtyLayout(plot, findGroupForPlot(plot.id)).catch(() => {});
        }
      });
    });
  });

  document.addEventListener('click', event => {
    const button = event.target.closest('[data-trend-year]');
    if (!button) return;
    const group = button.closest('.trend-year-controls');
    if (!group || group.getAttribute('aria-busy') === 'true') return;
    const plot = document.getElementById(button.getAttribute('aria-controls'));
    if (!plot) return;
    const needsRecovery =
      plot.dataset.pdfReady !== 'true' ||
      plot.dataset.periodError === 'true' ||
      plot.dataset.layoutDirty === 'true';
    if (button.getAttribute('aria-pressed') === 'true' && !needsRecovery) return;

    const prevWidth = captureWidthState(plot);
    const pressedButton = group.querySelector('button[aria-pressed="true"]');
    const prevPeriod =
      confirmedPeriod.get(plot.id) ||
      (pressedButton ? pressedButton.dataset.trendYear : '');
    const nextPeriod = button.dataset.trendYear;
    const statusEl = group.querySelector('[role="status"]');
    const token = (attemptToken.get(plot.id) || 0) + 1;
    attemptToken.set(plot.id, token);
    const isCurrent = () => attemptToken.get(plot.id) === token;

    group.setAttribute('aria-busy', 'true');
    plot.dataset.pdfReady = 'false';
    delete plot.dataset.periodError;
    delete plot.dataset.layoutDirty;

    let update;
    update = Promise.resolve().then(async () => {
      let dataCommitted = false;
      try {
        const views = readViews(plot);
        const view = views && views[nextPeriod];
        if (!view) throw new Error('Missing chart period view');
        await Plotly.react(plot, view.data, view.layout, plot._context);
        if (!isCurrent()) return;
        dataCommitted = true;

        const minWidthChanged = applyMinWidth(plot, view.minWidth);
        if (minWidthChanged) {
          try {
            await Plotly.Plots.resize(plot);
          } catch (_resizeErr) {
            if (!isCurrent()) return;
            applyCommittedUI(plot, group, button, view, nextPeriod);
            plot.dataset.layoutDirty = 'true';
            plot.dataset.pdfReady = 'false';
            if (statusEl) {
              statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
            }
            return;
          }
        }
        if (!isCurrent()) return;
        applyCommittedUI(plot, group, button, view, nextPeriod);
        if (!hasUsableGeometry(plot)) {
          plot.dataset.layoutDirty = 'true';
          plot.dataset.pdfReady = 'false';
          if (statusEl) {
            statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
          }
          return;
        }
        delete plot.dataset.layoutDirty;
        delete plot.dataset.periodError;
        plot.dataset.pdfReady = 'true';
        if (statusEl) statusEl.textContent = '';
        document.dispatchEvent(new Event('dashboard-chart-ready'));
      } catch (_updateErr) {
        if (!isCurrent()) return;
        if (!dataCommitted) {
          restoreWidthState(plot, prevWidth);
          let restored = false;
          try {
            const freshViews = readViews(plot);
            const prevView = freshViews && freshViews[prevPeriod];
            if (prevView) {
              await Plotly.react(plot, prevView.data, prevView.layout, plot._context);
              if (!isCurrent()) return;
              if (prevWidth.hasAttr && prevWidth.attr) {
                try {
                  await Plotly.Plots.resize(plot);
                } catch (_restoreResizeErr) {
                  plot.dataset.layoutDirty = 'true';
                  plot.dataset.pdfReady = 'false';
                  if (statusEl) {
                    statusEl.textContent = 'Unable to change year. Chart layout needs refresh before printing.';
                  }
                  return;
                }
              }
              restored = hasUsableGeometry(plot);
            }
          } catch (_rollbackErr) {
            restored = false;
          }
          if (!isCurrent()) return;
          if (restored) {
            delete plot.dataset.periodError;
            delete plot.dataset.layoutDirty;
            plot.dataset.pdfReady = 'true';
            if (statusEl) statusEl.textContent = 'Unable to change year. Try again.';
            document.dispatchEvent(new Event('dashboard-chart-ready'));
          } else {
            plot.dataset.periodError = 'true';
            plot.dataset.pdfReady = 'false';
            if (statusEl) {
              statusEl.textContent = 'Unable to change year or restore chart. Try again.';
            }
          }
        }
      } finally {
        pending.delete(update);
        if (isCurrent()) {
          group.removeAttribute('aria-busy');
        }
      }
    });
    pending.add(update);
  });

  document.addEventListener('dashboard-prepare-print', event => {
    event.detail.pending.push(
      Promise.all(Array.from(pending)).then(async () => {
        const dirtyPlots = Array.from(document.querySelectorAll('[data-layout-dirty="true"]'));
        for (const plot of dirtyPlots) {
          await retryDirtyLayout(plot, findGroupForPlot(plot.id));
        }
      })
    );
  });
})();
