(() => {
  const DEFAULT_PLOT_CONFIG = Object.freeze({
    responsive: true,
    displaylogo: false,
    displayModeBar: 'hover',
    modeBarButtonsToRemove: ['lasso2d', 'select2d', 'sendChartToCloud'],
  });

  const initializedPlots = new Set();

  const readExpectedPlotIds = () => {
    const source = document.getElementById('dashboard-plot-inventory');
    if (!source) return null;
    try {
      const parsed = JSON.parse(source.textContent);
      if (!Array.isArray(parsed) || parsed.length === 0) return null;
      const seen = new Set();
      for (const id of parsed) {
        if (typeof id !== 'string' || !id || seen.has(id)) return null;
        seen.add(id);
      }
      return parsed;
    } catch (_) {
      return null;
    }
  };

  const resolveValidatedPlots = () => {
    const expectedIds = readExpectedPlotIds();
    if (!expectedIds) return null;
    const discovered = Array.from(
      document.querySelectorAll('.chart-container .plotly-graph-div')
    );
    if (discovered.length !== expectedIds.length) return null;
    const byId = new Map();
    for (const el of discovered) {
      if (!el || !el.isConnected || !el.id || byId.has(el.id)) return null;
      byId.set(el.id, el);
    }
    const plots = [];
    for (const id of expectedIds) {
      const plot = byId.get(id);
      if (!plot || document.getElementById(id) !== plot) return null;
      const safeSelector = typeof CSS !== 'undefined' && typeof CSS.escape === 'function'
        ? `[id="${CSS.escape(id)}"]`
        : (/^[A-Za-z0-9_-]+$/.test(id) ? `[id="${id}"]` : null);
      if (safeSelector && document.querySelectorAll(safeSelector).length !== 1) return null;
      plots.push(plot);
    }
    return plots;
  };

  const hasChartError = plot => Boolean(
    plot && (
      plot.dataset.periodError === 'true' ||
      plot.dataset.layoutDirty === 'true' ||
      plot.dataset.categoryError === 'true'
    )
  );

  const isPlotInitialized = plot => {
    if (!plot || !plot.isConnected || !plot.id) return false;
    if (plot.dataset.chartInitialized === 'true') {
      initializedPlots.add(plot.id);
      return true;
    }
    return initializedPlots.has(plot.id);
  };

  const isPlotReady = plot => Boolean(
    plot &&
    plot.isConnected &&
    plot.classList.contains('js-plotly-plot') &&
    isPlotInitialized(plot) &&
    plot.dataset.pdfReady === 'true' &&
    !hasChartError(plot)
  );

  const allPlotsReady = () => {
    const plots = resolveValidatedPlots();
    return Boolean(
      plots &&
      plots.length > 0 &&
      plots.every(isPlotReady)
    );
  };

  const waitForInitialized = plotId => new Promise(resolve => {
    const current = document.getElementById(plotId);
    if (isPlotInitialized(current)) {
      resolve(current);
      return;
    }
    const check = () => {
      const candidate = document.getElementById(plotId);
      if (isPlotInitialized(candidate)) {
        document.removeEventListener('dashboard-chart-ready', check);
        resolve(candidate);
      }
    };
    document.addEventListener('dashboard-chart-ready', check);
  });

  const hasUsableGeometry = plot => Boolean(
    plot &&
    plot._fullLayout &&
    Number.isFinite(plot._fullLayout.width) &&
    plot._fullLayout.width > 0 &&
    Number.isFinite(plot._fullLayout.height) &&
    plot._fullLayout.height > 0 &&
    (!plot.getClientRects().length || plot.clientWidth > 0)
  );

  const captureWidthState = plot => ({
    hasAttr: Boolean(plot && Object.prototype.hasOwnProperty.call(plot.dataset, 'minWidth')),
    attr: (plot && plot.dataset && plot.dataset.minWidth) || '',
    css: (plot && plot.style && plot.style.getPropertyValue('--plot-min-width')) || '',
  });

  const restoreWidthState = (plot, prev) => {
    if (!plot || !prev) return;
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

  const purgeDetachedPlot = el => {
    if (!el || el.isConnected) return;
    try {
      if (typeof Plotly !== 'undefined' && typeof Plotly.purge === 'function') {
        Plotly.purge(el);
      }
    } catch (_) {
      // Ignore cleanup errors on detached or partially initialized plot nodes.
    }
  };

  const retirePlotNode = (oldPlot, plotId, widthState, abandonedOps = []) => {
    const preservedWidth = widthState || captureWidthState(oldPlot);
    const wasInitialized = Boolean(
      (oldPlot && oldPlot.dataset && oldPlot.dataset.chartInitialized === 'true') ||
      initializedPlots.has(plotId)
    );
    const freshPlot = document.createElement('div');
    freshPlot.id = plotId;
    freshPlot.className = 'plotly-graph-div';
    freshPlot.dataset.pdfReady = 'false';
    if (wasInitialized) {
      initializedPlots.add(plotId);
      freshPlot.dataset.chartInitialized = 'true';
    }
    restoreWidthState(freshPlot, preservedWidth);

    if (oldPlot && oldPlot.parentNode) {
      oldPlot.removeAttribute('id');
      oldPlot.replaceWith(freshPlot);
    }
    purgeDetachedPlot(oldPlot);
    abandonedOps.forEach(op => {
      if (!op) return;
      Promise.resolve(op).then(
        () => purgeDetachedPlot(oldPlot),
        () => purgeDetachedPlot(oldPlot)
      );
    });
    return document.getElementById(plotId) || freshPlot;
  };

  const raceTimeout = (promise, ms, code, message) => new Promise((resolve, reject) => {
    let settled = false;
    const timer = window.setTimeout(() => {
      if (settled) return;
      settled = true;
      const err = new Error(message || 'Chart operation timed out');
      err.code = code || 'CHART_UPDATE_TIMEOUT';
      reject(err);
    }, ms);
    Promise.resolve(promise).then(
      value => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        resolve(value);
      },
      err => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        reject(err);
      }
    );
  });

  document.addEventListener('dashboard-chart-ready', event => {
    const plotId = event && typeof event.detail === 'string' ? event.detail : '';
    if (plotId) {
      const plot = document.getElementById(plotId);
      if (plot && plot.dataset.chartInitialized === 'true') {
        initializedPlots.add(plotId);
      }
    }
  });

  window.__dashboardChartRuntime = Object.freeze({
    DEFAULT_PLOT_CONFIG,
    readExpectedPlotIds,
    resolveValidatedPlots,
    hasChartError,
    isPlotInitialized,
    isPlotReady,
    allPlotsReady,
    waitForInitialized,
    hasUsableGeometry,
    captureWidthState,
    restoreWidthState,
    purgeDetachedPlot,
    retirePlotNode,
    raceTimeout,
  });
})();
