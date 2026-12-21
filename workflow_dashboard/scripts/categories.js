(() => {
  const RESTYLE_TIMEOUT_MS = 15000;
  const runtime = window.__dashboardChartRuntime;
  const desiredByPlot = new Map();
  const inFlightByPlot = new Map();
  const plotQueues = new Map();
  const baselines = new Map();
  const confirmedVisibility = new Map();

  const cloneValue = value => JSON.parse(JSON.stringify(value));

  const actualTraceVisible = (plot, traceIndex) => {
    const trace = plot && Array.isArray(plot.data) ? plot.data[traceIndex] : null;
    if (!trace) return null;
    return trace.visible !== 'legendonly' && trace.visible !== false;
  };

  const captureConfirmedState = plot => {
    if (!plot || !runtime.isPlotInitialized(plot) || !Array.isArray(plot.data) || !plot.layout) {
      return;
    }
    const plotId = plot.id;
    if (!baselines.has(plotId)) {
      baselines.set(plotId, {
        data: cloneValue(plot.data),
        layout: cloneValue(plot.layout),
        config: plot._context ? { ...plot._context } : { ...runtime.DEFAULT_PLOT_CONFIG },
      });
    }
    if (!confirmedVisibility.has(plotId)) {
      const visMap = new Map();
      plot.data.forEach((trace, idx) => {
        visMap.set(idx, trace.visible !== 'legendonly' && trace.visible !== false);
      });
      confirmedVisibility.set(plotId, visMap);
    }
  };

  const syncButton = (button, plot, traceIndex) => {
    const actual = actualTraceVisible(plot, traceIndex);
    if (actual !== null && button) {
      button.setAttribute('aria-pressed', String(actual));
    }
    return actual;
  };

  const syncAllButtons = (plotId, plot) => {
    const visMap = confirmedVisibility.get(plotId);
    document.querySelectorAll(`.category-toggle[aria-controls="${plotId}"]`).forEach(button => {
      const idx = Number(button.dataset.categoryIndex);
      const actual = actualTraceVisible(plot, idx);
      if (actual !== null) {
        button.setAttribute('aria-pressed', String(actual));
        if (visMap) visMap.set(idx, actual);
      } else if (visMap && visMap.has(idx)) {
        button.setAttribute('aria-pressed', String(visMap.get(idx)));
      }
    });
  };

  const isolateAndRebuildPlot = async (oldPlot, plotId, abandonedOps = []) => {
    const baseline = baselines.get(plotId);
    const visMap = confirmedVisibility.get(plotId);
    const target = runtime.retirePlotNode(oldPlot, plotId, null, abandonedOps);
    if (!baseline) {
      target.dataset.categoryError = 'true';
      target.dataset.pdfReady = 'false';
      syncAllButtons(plotId, target);
      return null;
    }
    const rebuiltData = cloneValue(baseline.data);
    if (visMap) {
      rebuiltData.forEach((trace, idx) => {
        if (visMap.has(idx)) {
          trace.visible = visMap.get(idx) ? true : 'legendonly';
        }
      });
    }
    let newPlotOp = null;
    try {
      newPlotOp = Promise.resolve().then(() =>
        Plotly.newPlot(target, rebuiltData, cloneValue(baseline.layout), { ...baseline.config })
      );
      await runtime.raceTimeout(
        newPlotOp,
        RESTYLE_TIMEOUT_MS,
        'CATEGORY_RESTYLE_TIMEOUT',
        'Category restyle timed out'
      );
      if (!runtime.hasUsableGeometry(target)) {
        throw new Error('Rebuilt category chart geometry unusable');
      }
      delete target.dataset.categoryError;
      target.dataset.pdfReady = 'true';
      syncAllButtons(plotId, target);
      document.dispatchEvent(new Event('dashboard-chart-ready'));
      document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', { detail: plotId }));
      return target;
    } catch (rebuildErr) {
      if (rebuildErr && rebuildErr.code === 'CATEGORY_RESTYLE_TIMEOUT') {
        const fallback = runtime.retirePlotNode(target, plotId, null, [newPlotOp]);
        fallback.dataset.categoryError = 'true';
        fallback.dataset.pdfReady = 'false';
        syncAllButtons(plotId, fallback);
        return null;
      }
      const fallback = runtime.retirePlotNode(target, plotId, null, [newPlotOp]);
      fallback.dataset.categoryError = 'true';
      fallback.dataset.pdfReady = 'false';
      syncAllButtons(plotId, fallback);
      return null;
    }
  };

  const runPlotQueue = plotId => {
    const runner = (async () => {
      const initialPlot = document.getElementById(plotId);
      if (!initialPlot) return;
      if (!runtime.isPlotInitialized(initialPlot)) {
        const initializedPlot = await runtime.waitForInitialized(plotId);
        if (!initializedPlot) return;
      }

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
        let plot = document.getElementById(plotId);
        if (!plot) {
          inFlightMap.delete(traceIndex);
          continue;
        }
        if (plot.dataset.categoryError === 'true' || !plot.classList.contains('js-plotly-plot')) {
          plot = await isolateAndRebuildPlot(plot, plotId, []);
          if (!plot) {
            inFlightMap.delete(traceIndex);
            continue;
          }
        } else {
          captureConfirmedState(plot);
        }
        const visMap = confirmedVisibility.get(plotId);
        const prevActual =
          (visMap && visMap.has(traceIndex) ? visMap.get(traceIndex) : actualTraceVisible(plot, traceIndex));
        let restyleOp = null;
        try {
          restyleOp = Promise.resolve().then(() =>
            Plotly.restyle(plot, { visible: entry.desired ? true : 'legendonly' }, [traceIndex])
          );
          await runtime.raceTimeout(
            restyleOp,
            RESTYLE_TIMEOUT_MS,
            'CATEGORY_RESTYLE_TIMEOUT',
            'Category restyle timed out'
          );
          const nextActual = syncButton(entry.button, plot, traceIndex);
          if (visMap && nextActual !== null) {
            visMap.set(traceIndex, nextActual);
          }
          delete plot.dataset.categoryError;
          plot.dataset.pdfReady = 'true';
          document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', { detail: plot.id }));
        } catch (err) {
          if (err && err.code === 'CATEGORY_RESTYLE_TIMEOUT') {
            await isolateAndRebuildPlot(plot, plotId, [restyleOp]);
          } else {
            const currentActual = actualTraceVisible(plot, traceIndex);
            let isolatedOnRollbackTimeout = false;
            if (currentActual !== null && prevActual !== null && currentActual !== prevActual) {
              let rollbackOp = null;
              try {
                rollbackOp = Promise.resolve().then(() =>
                  Plotly.restyle(plot, { visible: prevActual ? true : 'legendonly' }, [traceIndex])
                );
                await runtime.raceTimeout(
                  rollbackOp,
                  RESTYLE_TIMEOUT_MS,
                  'CATEGORY_RESTYLE_TIMEOUT',
                  'Category restyle timed out'
                );
              } catch (rollbackErr) {
                if (rollbackErr && rollbackErr.code === 'CATEGORY_RESTYLE_TIMEOUT') {
                  await isolateAndRebuildPlot(plot, plotId, [rollbackOp]);
                  isolatedOnRollbackTimeout = true;
                }
              }
            }
            if (!isolatedOnRollbackTimeout) {
              const finalActual = syncButton(entry.button, plot, traceIndex);
              if (visMap && finalActual !== null) {
                visMap.set(traceIndex, finalActual);
              }
              if (finalActual !== null && prevActual !== null && finalActual !== prevActual) {
                document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', { detail: plot.id }));
              }
            }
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
    if (runtime.isPlotInitialized(plot)) {
      captureConfirmedState(plot);
    }
    const traceIndex = Number(button.dataset.categoryIndex);
    let desiredMap = desiredByPlot.get(plotId);
    if (!desiredMap) {
      desiredMap = new Map();
      desiredByPlot.set(plotId, desiredMap);
    }
    const inFlightMap = inFlightByPlot.get(plotId);
    const existing = desiredMap.get(traceIndex);
    const visMap = confirmedVisibility.get(plotId);
    const fallbackVisible =
      (runtime.isPlotInitialized(plot) ? actualTraceVisible(plot, traceIndex) : null) ??
      (visMap && visMap.has(traceIndex) ? visMap.get(traceIndex) : button.getAttribute('aria-pressed') === 'true');
    const currentIntended = existing
      ? existing.desired
      : (inFlightMap && inFlightMap.has(traceIndex)
          ? inFlightMap.get(traceIndex)
          : fallbackVisible);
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
