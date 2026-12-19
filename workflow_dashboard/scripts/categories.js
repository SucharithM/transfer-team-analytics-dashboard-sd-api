(() => {
  const RESTYLE_TIMEOUT_MS = 15000;
  const desiredByPlot = new Map();
  const inFlightByPlot = new Map();
  const plotQueues = new Map();

  const actualTraceVisible = (plot, traceIndex) => {
    const trace = plot && Array.isArray(plot.data) ? plot.data[traceIndex] : null;
    if (!trace) return null;
    return trace.visible !== 'legendonly' && trace.visible !== false;
  };

  const syncButton = (button, plot, traceIndex) => {
    const actual = actualTraceVisible(plot, traceIndex);
    if (actual !== null && button) {
      button.setAttribute('aria-pressed', String(actual));
    }
    return actual;
  };

  const raceTimeout = (promise, ms) => new Promise((resolve, reject) => {
    let settled = false;
    const timer = window.setTimeout(() => {
      if (settled) return;
      settled = true;
      reject(new Error('Category restyle timed out'));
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

  const runPlotQueue = plotId => {
    const runner = (async () => {
      const desiredMap = desiredByPlot.get(plotId);
      let inFlightMap = inFlightByPlot.get(plotId);
      if (!inFlightMap) {
        inFlightMap = new Map();
        inFlightByPlot.set(plotId, inFlightMap);
      }
      while (desiredMap && desiredMap.size > 0) {
        const iterator = desiredMap.entries().next();
        if (iterator.done) break;
        const [traceIndex, entry] = iterator.value;
        desiredMap.delete(traceIndex);
        inFlightMap.set(traceIndex, entry.desired);
        const plot = document.getElementById(plotId);
        if (!plot) {
          inFlightMap.delete(traceIndex);
          continue;
        }
        const prevActual = actualTraceVisible(plot, traceIndex);
        try {
          await raceTimeout(
            Promise.resolve().then(() =>
              Plotly.restyle(plot, { visible: entry.desired ? true : 'legendonly' }, [traceIndex])
            ),
            RESTYLE_TIMEOUT_MS
          );
          syncButton(entry.button, plot, traceIndex);
          document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', { detail: plot.id }));
        } catch (_err) {
          const currentActual = actualTraceVisible(plot, traceIndex);
          if (currentActual !== null && prevActual !== null && currentActual !== prevActual) {
            try {
              await raceTimeout(
                Promise.resolve().then(() =>
                  Plotly.restyle(plot, { visible: prevActual ? true : 'legendonly' }, [traceIndex])
                ),
                RESTYLE_TIMEOUT_MS
              );
            } catch (_rollbackErr) {
              // Fall through to reconcile button state strictly with actual trace visibility.
            }
          }
          const finalActual = syncButton(entry.button, plot, traceIndex);
          if (finalActual !== null && prevActual !== null && finalActual !== prevActual) {
            document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', { detail: plot.id }));
          }
        } finally {
          inFlightMap.delete(traceIndex);
        }
      }
    })().finally(() => {
      if (plotQueues.get(plotId) === runner) {
        plotQueues.delete(plotId);
      }
      const desiredMap = desiredByPlot.get(plotId);
      if (desiredMap && desiredMap.size === 0) {
        desiredByPlot.delete(plotId);
      }
      const inFlightMap = inFlightByPlot.get(plotId);
      if (inFlightMap && inFlightMap.size === 0) {
        inFlightByPlot.delete(plotId);
      }
    });
    plotQueues.set(plotId, runner);
    return runner;
  };

  document.addEventListener('click', event => {
    const button = event.target.closest('.category-toggle');
    if (!button || button.disabled) return;
    const plotId = button.getAttribute('aria-controls');
    const plot = plotId && document.getElementById(plotId);
    if (!plot) return;
    const traceIndex = Number(button.dataset.categoryIndex);
    let desiredMap = desiredByPlot.get(plotId);
    if (!desiredMap) {
      desiredMap = new Map();
      desiredByPlot.set(plotId, desiredMap);
    }
    const inFlightMap = inFlightByPlot.get(plotId);
    const existing = desiredMap.get(traceIndex);
    const currentIntended = existing
      ? existing.desired
      : (inFlightMap && inFlightMap.has(traceIndex)
          ? inFlightMap.get(traceIndex)
          : (actualTraceVisible(plot, traceIndex) ?? (button.getAttribute('aria-pressed') === 'true')));
    desiredMap.set(traceIndex, { button, desired: !currentIntended });
    if (!plotQueues.has(plotId)) {
      runPlotQueue(plotId);
    }
  });

  document.addEventListener('dashboard-prepare-print', event => {
    if (plotQueues.size > 0) {
      event.detail.pending.push(Promise.all(Array.from(plotQueues.values())));
    }
  });
})();
