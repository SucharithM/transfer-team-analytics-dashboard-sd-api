"""Shared Playwright browser probes for controlled Plotly, print, clock, and listener testing."""

from __future__ import annotations

import json


def install_browser_probes(
    page,
    *,
    plotly_rules=(),
    clock=False,
    clock_min_managed_ms=1000,
    track_resize_listeners=False,
):
    """Install test-scoped Plotly, print-spy, optional clock, and optional resize-listener probes."""
    config_json = json.dumps(
        {
            "plotlyRules": list(plotly_rules),
            "clock": bool(clock),
            "clockMinManagedMs": int(clock_min_managed_ms),
            "trackResizeListeners": bool(track_resize_listeners),
        }
    )
    page.add_init_script(
        f"""(() => {{
  const config = {config_json};
  const plotlyRules = config.plotlyRules.map(rule => ({{ once: true, ...rule }}));
  const plotlyCalls = [];
  const imageCaptures = [];
  const pendingMap = new Map();
  let seqCounter = 0;
  let tokenCounter = 0;

  let resizeListenerApi = null;
  if (config.trackResizeListeners) {{
    const activeResizeListeners = new Set();
    const origAdd = window.addEventListener.bind(window);
    const origRemove = window.removeEventListener.bind(window);
    window.addEventListener = function(type, listener, options) {{
      if (type === 'resize' && listener) {{
        activeResizeListeners.add(listener);
      }}
      return origAdd(type, listener, options);
    }};
    window.removeEventListener = function(type, listener, options) {{
      if (type === 'resize' && listener) {{
        activeResizeListeners.delete(listener);
      }}
      return origRemove(type, listener, options);
    }};
    resizeListenerApi = {{
      count: () => activeResizeListeners.size,
    }};
  }}

  const resolvePlotId = target => {{
    if (typeof target === 'string') return target;
    if (target && typeof target.id === 'string') return target.id;
    return '';
  }};

  const safeClone = value => {{
    if (value === undefined) return null;
    try {{
      return JSON.parse(JSON.stringify(value));
    }} catch (_) {{
      return null;
    }}
  }};

  const capturePlotState = target => {{
    const plot = typeof target === 'string' ? document.getElementById(target) : target;
    const plotId = resolvePlotId(target);
    const card = plot && plot.closest ? plot.closest('.chart-container') : null;
    const pressed = card ? card.querySelector('[data-trend-year][aria-pressed="true"]') : null;
    const summary = card ? card.querySelector('[data-trend-summary]') : null;
    const mtd = card ? card.querySelector('[data-trend-mtd-legend]') : null;
    const firstTrace = plot && Array.isArray(plot.data) && plot.data[0] ? plot.data[0] : null;
    const xVals = firstTrace && Array.isArray(firstTrace.x) ? firstTrace.x : [];
    const visibleTraces = plot && Array.isArray(plot.data)
      ? plot.data.map(trace => trace.visible === undefined ? true : trace.visible)
      : [];
    const fullVisibleTraces = plot && Array.isArray(plot._fullData)
      ? plot._fullData.map(trace => trace.visible === undefined ? true : trace.visible)
      : [];
    return {{
      plotId,
      xLength: xVals.length,
      xFirst: xVals.length ? String(xVals[0]) : null,
      xLast: xVals.length ? String(xVals[xVals.length - 1]) : null,
      firstTraceZ: firstTrace && firstTrace.z !== undefined ? safeClone(firstTrace.z) : null,
      firstTraceCustomdata: firstTrace && firstTrace.customdata !== undefined ? safeClone(firstTrace.customdata) : null,
      visibleTraces,
      fullVisibleTraces,
      selectedPeriod: pressed ? pressed.dataset.trendYear : null,
      selectedLabel: pressed ? pressed.textContent : null,
      summaryText: summary ? summary.textContent : null,
      mtdLegendHidden: mtd ? Boolean(mtd.hidden) : null,
      minWidth: plot && plot.dataset ? (plot.dataset.minWidth || null) : null,
      clientWidth: plot ? plot.clientWidth : null,
      fullLayoutWidth: plot && plot._fullLayout ? plot._fullLayout.width : null,
      fullLayoutHeight: plot && plot._fullLayout ? plot._fullLayout.height : null,
    }};
  }};

  const takeRule = (op, plotId) => {{
    for (let i = 0; i < plotlyRules.length; i++) {{
      const rule = plotlyRules[i];
      if (rule.op !== op) continue;
      if (rule.plotId && rule.plotId !== '*' && rule.plotId !== plotId) continue;
      if (rule.once !== false) plotlyRules.splice(i, 1);
      return rule;
    }}
    return null;
  }};

  const wrapMethod = (op, originalFn) => function(target, ...rest) {{
    const plotId = resolvePlotId(target);
    const seq = ++seqCounter;
    const callRecord = {{ seq, op, plotId }};
    plotlyCalls.push(callRecord);
    if (op === 'toImage') {{
      imageCaptures.push(capturePlotState(target));
    }}
    const rule = takeRule(op, plotId);
    if (!rule || rule.mode === 'pass') {{
      return originalFn(target, ...rest);
    }}
    if (rule.mode === 'throwSync') {{
      throw new Error(rule.message || ('Synthetic sync throw in ' + op));
    }}
    if (rule.mode === 'reject') {{
      if (rule.afterCall) {{
        return Promise.resolve(originalFn(target, ...rest)).then(() =>
          Promise.reject(new Error(rule.message || ('Synthetic post-call rejection in ' + op)))
        );
      }}
      return Promise.reject(new Error(rule.message || ('Synthetic rejection in ' + op)));
    }}
    if (rule.mode === 'never') {{
      if (rule.afterCall) {{
        Promise.resolve(originalFn(target, ...rest)).catch(() => {{}});
      }}
      return new Promise(() => {{}});
    }}
    if (rule.mode === 'holdBefore') {{
      const tokenId = ++tokenCounter;
      return new Promise((resolve, reject) => {{
        pendingMap.set(tokenId, {{
          id: tokenId,
          op,
          plotId,
          mode: 'holdBefore',
          release: () => {{
            pendingMap.delete(tokenId);
            try {{
              Promise.resolve(originalFn(target, ...rest)).then(resolve, reject);
            }} catch (err) {{
              reject(err);
            }}
          }},
          reject: msg => {{
            pendingMap.delete(tokenId);
            reject(new Error(msg || rule.message || ('Synthetic held rejection in ' + op)));
          }},
        }});
      }});
    }}
    if (rule.mode === 'holdAfter') {{
      const tokenId = ++tokenCounter;
      return Promise.resolve(originalFn(target, ...rest)).then(result => new Promise((resolve, reject) => {{
        pendingMap.set(tokenId, {{
          id: tokenId,
          op,
          plotId,
          mode: 'holdAfter',
          release: () => {{
            pendingMap.delete(tokenId);
            resolve(result);
          }},
          reject: msg => {{
            pendingMap.delete(tokenId);
            reject(new Error(msg || rule.message || ('Synthetic post-call held rejection in ' + op)));
          }},
        }});
      }}));
    }}
    return originalFn(target, ...rest);
  }};

  const instrumentPlotly = lib => {{
    if (!lib || lib.__dashboardProbeWrapped) return lib;
    lib.__dashboardProbeWrapped = true;
    const origNewPlot = lib.newPlot.bind(lib);
    const origReact = lib.react.bind(lib);
    const origRestyle = lib.restyle.bind(lib);
    const origToImage = lib.toImage.bind(lib);
    lib.newPlot = wrapMethod('newPlot', origNewPlot);
    lib.react = wrapMethod('react', origReact);
    lib.restyle = wrapMethod('restyle', origRestyle);
    lib.toImage = wrapMethod('toImage', origToImage);
    if (lib.Plots && typeof lib.Plots.resize === 'function') {{
      const origResize = lib.Plots.resize.bind(lib.Plots);
      lib.Plots.resize = wrapMethod('resize', origResize);
    }}
    return lib;
  }};

  let currentPlotly = window.Plotly;
  if (currentPlotly) {{
    instrumentPlotly(currentPlotly);
  }} else {{
    Object.defineProperty(window, 'Plotly', {{
      configurable: true,
      get() {{ return currentPlotly; }},
      set(val) {{
        currentPlotly = instrumentPlotly(val);
      }},
    }});
  }}

  // Print spy (preserves window.printCalls compatibility)
  const printState = {{
    mode: 'pass',
    throwMessage: 'Synthetic print failure',
    calls: [],
  }};
  window.printCalls = 0;
  window.print = () => {{
    if (printState.mode === 'throw') {{
      throw new Error(printState.throwMessage);
    }}
    window.printCalls++;
    const summaries = {{}};
    document.querySelectorAll('[data-trend-summary]').forEach(el => {{
      summaries[el.dataset.trendSummary] = el.textContent;
    }});
    const pressed = {{}};
    document.querySelectorAll('[data-trend-year][aria-pressed="true"]').forEach(btn => {{
      pressed[btn.getAttribute('aria-controls')] = btn.dataset.trendYear;
    }});
    printState.calls.push({{
      index: window.printCalls,
      pdfPrepared: document.body.classList.contains('pdf-prepared'),
      pdfChartCount: document.querySelectorAll('.pdf-chart').length,
      summaries,
      pressed,
    }});
  }};

  // Optional controlled clock for deterministic deadline testing
  let clockApi = null;
  if (config.clock) {{
    const origSetTimeout = window.setTimeout.bind(window);
    const origClearTimeout = window.clearTimeout.bind(window);
    const origDateNow = Date.now.bind(Date);
    const origPerfNow = performance.now.bind(performance);
    const minManaged = config.clockMinManagedMs;
    let virtualOffset = 0;
    let nextTimerId = 900000;
    const timers = new Map();

    const nowDate = () => origDateNow() + virtualOffset;
    const nowPerf = () => origPerfNow() + virtualOffset;
    Date.now = nowDate;
    performance.now = nowPerf;

    window.setTimeout = (fn, delay = 0, ...args) => {{
      const ms = Number(delay) || 0;
      if (ms < minManaged) {{
        return origSetTimeout(fn, ms, ...args);
      }}
      const id = ++nextTimerId;
      timers.set(id, {{
        id,
        fn,
        args,
        delay: ms,
        fireAt: nowPerf() + ms,
      }});
      return id;
    }};
    window.clearTimeout = id => {{
      if (timers.has(id)) {{
        timers.delete(id);
        return;
      }}
      origClearTimeout(id);
    }};
    clockApi = {{
      advance: ms => {{
        const target = nowPerf() + Number(ms);
        while (true) {{
          let earliest = null;
          for (const entry of timers.values()) {{
            if (entry.fireAt <= target && (!earliest || entry.fireAt < earliest.fireAt)) {{
              earliest = entry;
            }}
          }}
          if (!earliest) break;
          timers.delete(earliest.id);
          const delta = earliest.fireAt - nowPerf();
          if (delta > 0) virtualOffset += delta;
          if (typeof earliest.fn === 'function') {{
            earliest.fn(...earliest.args);
          }}
        }}
        const rem = target - nowPerf();
        if (rem > 0) virtualOffset += rem;
      }},
      pendingTimers: () => Array.from(timers.values()).map(t => ({{
        id: t.id,
        delay: t.delay,
        remaining: Math.max(0, t.fireAt - nowPerf()),
      }})),
    }};
  }}

  // Optional Image.prototype.decode override support
  const origDecode = HTMLImageElement.prototype.decode;
  let decodeRule = null;
  let decodePending = null;
  HTMLImageElement.prototype.decode = function(...args) {{
    if (!decodeRule) return origDecode.apply(this, args);
    const rule = decodeRule;
    if (rule.once !== false) decodeRule = null;
    if (rule.mode === 'reject') {{
      return Promise.reject(new Error(rule.message || 'Synthetic decode rejection'));
    }}
    if (rule.mode === 'hold') {{
      return new Promise((resolve, reject) => {{
        decodePending = {{
          release: () => {{
            decodePending = null;
            origDecode.apply(this, args).then(resolve, reject);
          }},
          reject: msg => {{
            decodePending = null;
            reject(new Error(msg || 'Synthetic held decode rejection'));
          }},
        }};
      }});
    }}
    if (rule.mode === 'never') {{
      return new Promise(() => {{}});
    }}
    return origDecode.apply(this, args);
  }};

  window.__dashboardProbe = {{
    plotly: {{
      calls: plotlyCalls,
      imageCaptures,
      setRule: (op, plotId, rule) => {{
        plotlyRules.push({{ once: true, op, plotId, ...rule }});
      }},
      clearRules: op => {{
        for (let i = plotlyRules.length - 1; i >= 0; i--) {{
          if (!op || plotlyRules[i].op === op) plotlyRules.splice(i, 1);
        }}
      }},
      pending: (op, plotId) => Array.from(pendingMap.values())
        .filter(item => (!op || item.op === op) && (!plotId || item.plotId === plotId))
        .map(item => ({{ id: item.id, op: item.op, plotId: item.plotId, mode: item.mode }})),
      release: id => {{
        const entry = pendingMap.get(id);
        if (entry) entry.release();
        return Boolean(entry);
      }},
      reject: (id, message) => {{
        const entry = pendingMap.get(id);
        if (entry) entry.reject(message);
        return Boolean(entry);
      }},
      releaseMatching: (op, plotId) => {{
        let count = 0;
        for (const entry of Array.from(pendingMap.values())) {{
          if ((!op || entry.op === op) && (!plotId || entry.plotId === plotId)) {{
            entry.release();
            count++;
          }}
        }}
        return count;
      }},
      rejectMatching: (op, plotId, message) => {{
        let count = 0;
        for (const entry of Array.from(pendingMap.values())) {{
          if ((!op || entry.op === op) && (!plotId || entry.plotId === plotId)) {{
            entry.reject(message);
            count++;
          }}
        }}
        return count;
      }},
    }},
    print: {{
      get calls() {{ return printState.calls; }},
      setMode: (mode, message) => {{
        printState.mode = mode;
        if (message) printState.throwMessage = message;
      }},
      reset: () => {{
        printState.mode = 'pass';
        printState.calls.length = 0;
        window.printCalls = 0;
      }},
    }},
    clock: clockApi,
    resizeListeners: resizeListenerApi,
    imageDecode: {{
      setRule: rule => {{ decodeRule = rule; }},
      hasPending: () => Boolean(decodePending),
      release: () => {{ if (decodePending) decodePending.release(); }},
      reject: msg => {{ if (decodePending) decodePending.reject(msg); }},
    }},
  }};
}})();"""
    )
