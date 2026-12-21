(() => {
  const UPDATE_TIMEOUT_MS = 15000;
  const runtime = window.__dashboardChartRuntime;
  const states = new Map();

  const getState = plotId => {
    let state = states.get(plotId);
    if (!state) {
      state = {
        token: 0,
        active: null,
        confirmedPeriod: '',
        preInitSelection: null,
        preInitPromise: null,
        resolvePreInit: null,
      };
      states.set(plotId, state);
    }
    return state;
  };

  const readViews = plot => {
    const script = plot && document.getElementById(plot.id + '-years');
    return script ? JSON.parse(script.textContent) : null;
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
    const state = getState(plot.id);
    state.confirmedPeriod = periodKey;
    plot.dataset.confirmedPeriod = periodKey;
    document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', { detail: plot.id }));
  };

  const isolateAndRebuildPlot = async (
    oldPlot,
    plotId,
    targetPeriod,
    targetWidth,
    plotConfig,
    abandonedOps,
    isCurrent,
    onTargetCreated,
    onOpStarted
  ) => {
    if (!isCurrent()) {
      return { ok: false, superseded: true, layoutDirty: false, dataRendered: false, plot: null };
    }
    const target = runtime.retirePlotNode(oldPlot, plotId, targetWidth, abandonedOps);
    if (onTargetCreated) onTargetCreated(target);
    if (targetPeriod) {
      target.dataset.confirmedPeriod = targetPeriod;
    }
    let newPlotOp = null;
    let resizeOp = null;
    let dataRendered = false;
    try {
      const freshViews = readViews(target);
      const targetView = freshViews && freshViews[targetPeriod];
      if (!targetView) throw new Error('Missing confirmed period payload');
      if (!isCurrent()) {
        runtime.purgeDetachedPlot(target);
        return { ok: false, superseded: true, layoutDirty: false, dataRendered: false, plot: null };
      }
      newPlotOp = Promise.resolve().then(() =>
        Plotly.newPlot(target, targetView.data, targetView.layout, plotConfig)
      );
      if (onOpStarted) onOpStarted(newPlotOp);
      await runtime.raceTimeout(
        newPlotOp,
        UPDATE_TIMEOUT_MS,
        'CHART_UPDATE_TIMEOUT',
        'Chart operation timed out'
      );
      if (!isCurrent()) {
        runtime.purgeDetachedPlot(target);
        return { ok: false, superseded: true, layoutDirty: false, dataRendered: false, plot: null };
      }
      dataRendered = true;
      if (targetWidth.hasAttr && targetWidth.attr) {
        resizeOp = Promise.resolve().then(() => Plotly.Plots.resize(target));
        if (onOpStarted) onOpStarted(resizeOp);
        await runtime.raceTimeout(
          resizeOp,
          UPDATE_TIMEOUT_MS,
          'CHART_UPDATE_TIMEOUT',
          'Chart operation timed out'
        );
        if (!isCurrent()) {
          runtime.purgeDetachedPlot(target);
          return { ok: false, superseded: true, layoutDirty: false, dataRendered: false, plot: null };
        }
      }
      if (!runtime.hasUsableGeometry(target)) {
        delete target.dataset.periodError;
        target.dataset.confirmedPeriod = targetPeriod;
        target.dataset.layoutDirty = 'true';
        target.dataset.pdfReady = 'false';
        return { ok: false, superseded: false, layoutDirty: true, dataRendered: true, plot: target };
      }
      target.dataset.confirmedPeriod = targetPeriod;
      delete target.dataset.periodError;
      delete target.dataset.layoutDirty;
      target.dataset.pdfReady = 'true';
      document.dispatchEvent(new Event('dashboard-chart-ready'));
      return { ok: true, superseded: false, layoutDirty: false, dataRendered: true, plot: target };
    } catch (rebuildErr) {
      if (!isCurrent()) {
        runtime.purgeDetachedPlot(target);
        return { ok: false, superseded: true, layoutDirty: false, dataRendered: false, plot: null };
      }
      if (dataRendered && (!rebuildErr || rebuildErr.code !== 'CHART_UPDATE_TIMEOUT')) {
        delete target.dataset.periodError;
        target.dataset.confirmedPeriod = targetPeriod;
        target.dataset.layoutDirty = 'true';
        target.dataset.pdfReady = 'false';
        return { ok: false, superseded: false, layoutDirty: true, dataRendered: true, plot: target };
      }
      // Isolate any failed or timed-out recovery node so no unverified chart stays visible.
      const fallback = runtime.retirePlotNode(target, plotId, targetWidth, [newPlotOp, resizeOp]);
      if (onTargetCreated) onTargetCreated(fallback);
      if (targetPeriod) {
        fallback.dataset.confirmedPeriod = targetPeriod;
      }
      fallback.dataset.periodError = 'true';
      fallback.dataset.pdfReady = 'false';
      return { ok: false, superseded: false, layoutDirty: false, dataRendered: false, plot: fallback };
    }
  };

  const retryDirtyLayout = (plot, group) => {
    if (!plot || !runtime.isPlotInitialized(plot)) return Promise.resolve();
    if (plot.dataset.layoutDirty !== 'true' || plot.dataset.periodError === 'true') {
      return Promise.resolve();
    }
    const plotId = plot.id;
    const state = getState(plotId);
    if (state.active) {
      return state.active.promise;
    }
    if (group && group.getAttribute('aria-busy') === 'true') {
      return Promise.resolve();
    }

    const token = ++state.token;
    const isCurrent = () => state.token === token;
    const statusEl = group ? group.querySelector('[role="status"]') : null;
    const prevWidth = runtime.captureWidthState(plot);
    const periodKey = state.confirmedPeriod || plot.dataset.confirmedPeriod || '';
    const plotConfig = plot._context ? { ...plot._context } : { ...runtime.DEFAULT_PLOT_CONFIG };
    const entry = {
      kind: 'repair',
      token,
      target: plot,
      inFlightOps: [],
      promise: null,
    };

    const run = Promise.resolve().then(async () => {
      let resizeOp = null;
      try {
        resizeOp = Promise.resolve().then(() => Plotly.Plots.resize(plot));
        entry.inFlightOps.push(resizeOp);
        await runtime.raceTimeout(
          resizeOp,
          UPDATE_TIMEOUT_MS,
          'CHART_UPDATE_TIMEOUT',
          'Chart operation timed out'
        );
      } catch (err) {
        if (!isCurrent()) return;
        if (err && err.code === 'CHART_UPDATE_TIMEOUT' && periodKey) {
          const rebuilt = await isolateAndRebuildPlot(
            plot,
            plotId,
            periodKey,
            prevWidth,
            plotConfig,
            [resizeOp],
            isCurrent,
            nextTarget => { entry.target = nextTarget; },
            op => { entry.inFlightOps.push(op); }
          );
          if (!isCurrent() || rebuilt.superseded) return;
          if (rebuilt.ok) {
            if (statusEl) statusEl.textContent = '';
            return;
          }
          if (statusEl) {
            statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
          }
          throw err;
        }
        plot.dataset.layoutDirty = 'true';
        plot.dataset.pdfReady = 'false';
        if (statusEl) {
          statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
        }
        throw err;
      }
      if (!isCurrent()) return;
      if (!runtime.hasUsableGeometry(plot)) {
        plot.dataset.layoutDirty = 'true';
        plot.dataset.pdfReady = 'false';
        if (statusEl) {
          statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
        }
        throw new Error('Unusable chart geometry after resize');
      }
      delete plot.dataset.layoutDirty;
      plot.dataset.pdfReady = 'true';
      if (statusEl) statusEl.textContent = '';
      document.dispatchEvent(new Event('dashboard-chart-ready'));
    }).finally(() => {
      if (state.active === entry) {
        state.active = null;
      }
    });

    entry.promise = run;
    state.active = entry;
    return run;
  };

  const startPeriodSelection = (group, button, plotId) => {
    let plot = document.getElementById(plotId);
    if (!plot || !runtime.isPlotInitialized(plot)) return null;
    const state = getState(plotId);
    if (group.getAttribute('aria-busy') === 'true') return null;

    const needsRecovery =
      plot.dataset.pdfReady !== 'true' ||
      plot.dataset.periodError === 'true' ||
      plot.dataset.layoutDirty === 'true';
    if (button.getAttribute('aria-pressed') === 'true' && !needsRecovery && !state.active) {
      return null;
    }

    const prevWidth = runtime.captureWidthState(plot);
    const pressedButton = group.querySelector('button[aria-pressed="true"]');
    const prevPeriod =
      state.confirmedPeriod ||
      (pressedButton ? pressedButton.dataset.trendYear : '');
    const nextPeriod = button.dataset.trendYear;
    const statusEl = group.querySelector('[role="status"]');
    const plotConfig = plot._context ? { ...plot._context } : { ...runtime.DEFAULT_PLOT_CONFIG };

    const token = ++state.token;
    const isCurrent = () => state.token === token;

    // If a background repair is active on this plot, immediately detach and retire its
    // target node so any late completion, rejection, or timeout stays isolated from live DOM.
    if (state.active && state.active.kind === 'repair') {
      const superseded = state.active;
      state.active = null;
      plot = runtime.retirePlotNode(
        superseded.target || plot,
        plotId,
        prevWidth,
        superseded.inFlightOps
      );
      if (prevPeriod) {
        plot.dataset.confirmedPeriod = prevPeriod;
      }
    }

    group.setAttribute('aria-busy', 'true');
    plot.dataset.pdfReady = 'false';
    delete plot.dataset.periodError;
    delete plot.dataset.layoutDirty;

    const entry = {
      kind: 'select',
      token,
      target: plot,
      inFlightOps: [],
      promise: null,
    };

    const runTimedOutRecovery = async (targetPeriod, targetWidth, abandonedOps) =>
      isolateAndRebuildPlot(
        entry.target,
        plotId,
        targetPeriod,
        targetWidth,
        plotConfig,
        abandonedOps,
        isCurrent,
        nextTarget => { entry.target = nextTarget; },
        op => { entry.inFlightOps.push(op); }
      );

    const update = Promise.resolve().then(async () => {
      let dataCommitted = false;
      let reactOp = null;
      let resizeOp = null;
      try {
        const views = readViews(plot);
        const view = views && views[nextPeriod];
        if (!view) throw new Error('Missing chart period view');
        reactOp = Promise.resolve().then(() =>
          Plotly.react(plot, view.data, view.layout, plotConfig)
        );
        entry.inFlightOps.push(reactOp);
        await runtime.raceTimeout(
          reactOp,
          UPDATE_TIMEOUT_MS,
          'CHART_UPDATE_TIMEOUT',
          'Chart operation timed out'
        );
        if (!isCurrent()) return;
        dataCommitted = true;

        const minWidthChanged = applyMinWidth(plot, view.minWidth);
        if (minWidthChanged) {
          try {
            resizeOp = Promise.resolve().then(() => Plotly.Plots.resize(plot));
            entry.inFlightOps.push(resizeOp);
            await runtime.raceTimeout(
              resizeOp,
              UPDATE_TIMEOUT_MS,
              'CHART_UPDATE_TIMEOUT',
              'Chart operation timed out'
            );
          } catch (resizeErr) {
            if (!isCurrent()) return;
            if (resizeErr && resizeErr.code === 'CHART_UPDATE_TIMEOUT') {
              const nextWidth = runtime.captureWidthState(plot);
              const rebuilt = await runTimedOutRecovery(nextPeriod, nextWidth, [resizeOp]);
              if (!isCurrent() || rebuilt.superseded) return;
              if (rebuilt.ok) {
                applyCommittedUI(rebuilt.plot, group, button, view, nextPeriod);
                if (statusEl) statusEl.textContent = '';
              } else if (rebuilt.layoutDirty && rebuilt.dataRendered) {
                applyCommittedUI(rebuilt.plot, group, button, view, nextPeriod);
                if (statusEl) {
                  statusEl.textContent = 'Chart layout needs refresh before printing. Try again.';
                }
              } else {
                rebuilt.plot.dataset.confirmedPeriod = prevPeriod;
                if (statusEl) {
                  statusEl.textContent =
                    'Chart update timed out and recovery failed. Try again or reload.';
                }
              }
              return;
            }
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
        if (!runtime.hasUsableGeometry(plot)) {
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
      } catch (updateErr) {
        if (!isCurrent()) return;
        if (!dataCommitted) {
          if (updateErr && updateErr.code === 'CHART_UPDATE_TIMEOUT') {
            const rebuilt = await runTimedOutRecovery(prevPeriod, prevWidth, [reactOp]);
            if (!isCurrent() || rebuilt.superseded) return;
            if (statusEl) {
              if (rebuilt.ok) {
                statusEl.textContent = 'Chart update timed out. Previous view restored; try again.';
              } else if (rebuilt.layoutDirty && rebuilt.dataRendered) {
                statusEl.textContent =
                  'Chart update timed out. Chart layout needs refresh before printing.';
              } else {
                statusEl.textContent =
                  'Chart update timed out and recovery failed. Try again or reload.';
              }
            }
            return;
          }
          runtime.restoreWidthState(plot, prevWidth);
          let restored = false;
          let rollbackReactOp = null;
          let rollbackResizeOp = null;
          try {
            const freshViews = readViews(plot);
            const prevView = freshViews && freshViews[prevPeriod];
            if (prevView) {
              rollbackReactOp = Promise.resolve().then(() =>
                Plotly.react(plot, prevView.data, prevView.layout, plotConfig)
              );
              entry.inFlightOps.push(rollbackReactOp);
              await runtime.raceTimeout(
                rollbackReactOp,
                UPDATE_TIMEOUT_MS,
                'CHART_UPDATE_TIMEOUT',
                'Chart operation timed out'
              );
              if (!isCurrent()) return;
              if (prevWidth.hasAttr && prevWidth.attr) {
                try {
                  rollbackResizeOp = Promise.resolve().then(() => Plotly.Plots.resize(plot));
                  entry.inFlightOps.push(rollbackResizeOp);
                  await runtime.raceTimeout(
                    rollbackResizeOp,
                    UPDATE_TIMEOUT_MS,
                    'CHART_UPDATE_TIMEOUT',
                    'Chart operation timed out'
                  );
                } catch (restoreResizeErr) {
                  if (restoreResizeErr && restoreResizeErr.code === 'CHART_UPDATE_TIMEOUT') {
                    throw restoreResizeErr;
                  }
                  plot.dataset.layoutDirty = 'true';
                  plot.dataset.pdfReady = 'false';
                  if (statusEl) {
                    statusEl.textContent =
                      'Unable to change year. Chart layout needs refresh before printing.';
                  }
                  return;
                }
              }
              restored = runtime.hasUsableGeometry(plot);
            }
          } catch (rollbackErr) {
            if (!isCurrent()) return;
            if (rollbackErr && rollbackErr.code === 'CHART_UPDATE_TIMEOUT') {
              const rebuilt = await runTimedOutRecovery(
                prevPeriod,
                prevWidth,
                [rollbackReactOp, rollbackResizeOp]
              );
              if (!isCurrent() || rebuilt.superseded) return;
              if (statusEl) {
                if (rebuilt.ok) {
                  statusEl.textContent =
                    'Chart update timed out. Previous view restored; try again.';
                } else if (rebuilt.layoutDirty && rebuilt.dataRendered) {
                  statusEl.textContent =
                    'Chart update timed out. Chart layout needs refresh before printing.';
                } else {
                  statusEl.textContent =
                    'Chart update timed out and recovery failed. Try again or reload.';
                }
              }
              return;
            }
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
            const fallback = runtime.retirePlotNode(
              entry.target,
              plotId,
              prevWidth,
              entry.inFlightOps
            );
            entry.target = fallback;
            if (prevPeriod) {
              fallback.dataset.confirmedPeriod = prevPeriod;
            }
            fallback.dataset.periodError = 'true';
            fallback.dataset.pdfReady = 'false';
            if (statusEl) {
              statusEl.textContent = 'Unable to change year or restore chart. Try again.';
            }
          }
        }
      } finally {
        if (state.active === entry) {
          state.active = null;
        }
        if (isCurrent()) {
          group.removeAttribute('aria-busy');
        }
      }
    });

    entry.promise = update;
    state.active = entry;
    return update;
  };

  const drainPreInitSelection = plotId => {
    const state = states.get(plotId);
    if (!state || !state.preInitSelection) return;
    const plot = document.getElementById(plotId);
    if (!runtime.isPlotInitialized(plot)) return;
    const queued = state.preInitSelection;
    state.preInitSelection = null;
    const finishPreInit = state.resolvePreInit;
    state.resolvePreInit = null;
    const op = startPeriodSelection(queued.group, queued.button, plotId);
    Promise.resolve(op).finally(() => {
      if (state.preInitPromise && !state.preInitSelection && !state.resolvePreInit) {
        state.preInitPromise = null;
      }
      if (finishPreInit) finishPreInit();
    });
  };

  const queuePreInitSelection = (group, button, plotId) => {
    const state = getState(plotId);
    state.preInitSelection = { group, button, periodKey: button.dataset.trendYear };
    if (!state.preInitPromise) {
      state.preInitPromise = new Promise(resolve => {
        state.resolvePreInit = resolve;
      });
    }
  };

  document.querySelectorAll('.trend-year-controls button[aria-pressed="true"]').forEach(button => {
    const plotId = button.getAttribute('aria-controls');
    const plot = document.getElementById(plotId);
    const views = readViews(plot);
    if (!plot || !views) return;
    const initialKey = button.dataset.trendYear;
    const state = getState(plot.id);
    state.confirmedPeriod = initialKey;
    plot.dataset.confirmedPeriod = initialKey;
    const view = views[initialKey];
    if (view && typeof view.minWidth === 'number' && applyMinWidth(plot, view.minWidth)) {
      const resizeInitial = targetPlot => {
        if (!targetPlot || !targetPlot._fullLayout || state.active || state.preInitSelection) return;
        Promise.resolve()
          .then(() => Plotly.Plots.resize(targetPlot))
          .catch(() => {
            targetPlot.dataset.layoutDirty = 'true';
            targetPlot.dataset.pdfReady = 'false';
          });
      };
      if (runtime.isPlotInitialized(plot)) {
        resizeInitial(plot);
      } else {
        runtime.waitForInitialized(plot.id).then(resizeInitial);
      }
    }
  });

  document.addEventListener('dashboard-chart-ready', event => {
    const plotId = event && typeof event.detail === 'string' ? event.detail : '';
    if (plotId) {
      drainPreInitSelection(plotId);
      return;
    }
    states.forEach((_state, id) => {
      drainPreInitSelection(id);
    });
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
    const plotId = button.getAttribute('aria-controls');
    const plot = document.getElementById(plotId);
    if (!plot) return;
    if (!runtime.isPlotInitialized(plot)) {
      queuePreInitSelection(group, button, plotId);
      return;
    }
    startPeriodSelection(group, button, plotId);
  });

  document.addEventListener('dashboard-prepare-print', event => {
    const waitAll = async () => {
      while (true) {
        const work = [];
        states.forEach(state => {
          if (state.preInitPromise) work.push(state.preInitPromise);
          if (state.active && state.active.promise) work.push(state.active.promise);
        });
        if (!work.length) break;
        await Promise.all(work);
      }
      const dirtyPlots = Array.from(document.querySelectorAll('[data-layout-dirty="true"]'));
      for (const plot of dirtyPlots) {
        await retryDirtyLayout(plot, findGroupForPlot(plot.id));
      }
    };
    event.detail.pending.push(waitAll());
  });
})();
