(() => {
  const PRINT_BUDGET_MS = 30000;
  const button = document.getElementById("save-pdf");
  const status = document.getElementById("pdf-export-status");
  if (!button || !status) return;
  const label = button.querySelector(".pdf-button-label");
  const exportControl = button.closest(".pdf-export");
  const messagesSource = document.getElementById("pdf-export-messages");
  const messages = messagesSource ? JSON.parse(messagesSource.textContent) : {
    ready: "Save PDF / Print",
    preparing: "Preparing PDF...",
    error: "Unable to prepare PDF. Try again.",
  };

  let activeAttempt = null;
  let attemptCounter = 0;
  let nativePrintRestorations = [];

  const restoreNativePrintPlots = () => {
    if (!nativePrintRestorations.length) return;
    const pending = nativePrintRestorations;
    nativePrintRestorations = [];
    for (let i = pending.length - 1; i >= 0; i--) {
      try {
        pending[i]();
      } catch (_) {
        // Ignore cleanup errors on detached nodes.
      }
    }
  };

  const scaleLivePlotsForNativePrint = () => {
    restoreNativePrintPlots();
    if (document.body.classList.contains("pdf-prepared")) return;
    document.querySelectorAll(".chart-container .js-plotly-plot").forEach(plot => {
      const container = plot.querySelector(".svg-container");
      const svgs = Array.from(plot.querySelectorAll("svg.main-svg"));
      if (!container || !svgs.length) return;
      const primary = svgs[0];
      const rawW = Number.parseFloat(primary.getAttribute("width")) ||
        (plot._fullLayout && Number(plot._fullLayout.width)) || 0;
      const rawH = Number.parseFloat(primary.getAttribute("height")) ||
        (plot._fullLayout && Number(plot._fullLayout.height)) || 0;
      if (!Number.isFinite(rawW) || rawW <= 0 || !Number.isFinite(rawH) || rawH <= 0) return;

      const prevContainerStyle = container.getAttribute("style");
      nativePrintRestorations.push(() => {
        if (prevContainerStyle === null) container.removeAttribute("style");
        else container.setAttribute("style", prevContainerStyle);
      });
      container.style.width = "100%";
      container.style.height = `${rawH}px`;

      svgs.forEach(svg => {
        const w = Number.parseFloat(svg.getAttribute("width")) || rawW;
        const h = Number.parseFloat(svg.getAttribute("height")) || rawH;
        const prevViewBox = svg.getAttribute("viewBox");
        const prevPreserve = svg.getAttribute("preserveAspectRatio");
        const prevW = svg.getAttribute("width");
        const prevH = svg.getAttribute("height");
        nativePrintRestorations.push(() => {
          if (prevViewBox === null) svg.removeAttribute("viewBox");
          else svg.setAttribute("viewBox", prevViewBox);
          if (prevPreserve === null) svg.removeAttribute("preserveAspectRatio");
          else svg.setAttribute("preserveAspectRatio", prevPreserve);
          if (prevW === null) svg.removeAttribute("width");
          else svg.setAttribute("width", prevW);
          if (prevH === null) svg.removeAttribute("height");
          else svg.setAttribute("height", prevH);
        });
        if (!prevViewBox) {
          svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
        }
        svg.setAttribute("preserveAspectRatio", "xMidYMin meet");
        svg.setAttribute("width", "100%");
        svg.setAttribute("height", "100%");
      });
    });
  };

  window.addEventListener("beforeprint", scaleLivePlotsForNativePrint);

  const isActive = attempt => Boolean(attempt && activeAttempt === attempt && !attempt.cancelled);

  const runtime = window.__dashboardChartRuntime;
  const resolveValidatedPlots = () => (runtime ? runtime.resolveValidatedPlots() : null);
  const hasChartError = plot => (runtime ? runtime.hasChartError(plot) : true);

  const lockableControls = () => Array.from(
    document.querySelectorAll('[data-trend-year], .category-toggle')
  );

  const cleanupAttempt = attempt => {
    if (!attempt) return;
    attempt.cancelled = true;
    if (attempt.timer !== null) {
      window.clearTimeout(attempt.timer);
      attempt.timer = null;
    }
    attempt.listeners.forEach(([target, type, fn]) => {
      target.removeEventListener(type, fn);
    });
    attempt.listeners = [];
    attempt.snapshots.forEach(image => image.remove());
    attempt.snapshots = [];
    if (activeAttempt === attempt) {
      document.body.classList.remove("pdf-prepared");
      activeAttempt = null;
      button.disabled = false;
      attempt.savedDisabled.forEach((wasDisabled, control) => {
        control.disabled = wasDisabled;
      });
      button.removeAttribute("aria-busy");
      exportControl.classList.remove("is-preparing");
      label.textContent = messages.ready;
      status.classList.remove("is-error");
      status.textContent = "";
    }
  };

  const failAttempt = (attempt, error) => {
    if (!isActive(attempt)) return;
    const rejectAbort = attempt.abortReject;
    cleanupAttempt(attempt);
    rejectAbort(error || new Error("PDF preparation failed"));
    status.classList.add("is-error");
    status.textContent = messages.error;
    button.focus({ preventScroll: true });
  };

  const raceAttempt = (attempt, promise) => {
    const guarded = Promise.resolve(promise);
    // Prevent unhandled rejections if the attempt is cancelled before the underlying promise settles.
    guarded.catch(() => {});
    if (!isActive(attempt)) {
      return Promise.reject(new Error("Print attempt cancelled"));
    }
    return Promise.race([guarded, attempt.abortPromise]);
  };

  window.addEventListener("afterprint", () => {
    restoreNativePrintPlots();
    if (activeAttempt && activeAttempt.dialogOpened && document.body.classList.contains("pdf-prepared")) {
      cleanupAttempt(activeAttempt);
      button.focus({ preventScroll: true });
    }
  });

  const isSequence = value => Array.isArray(value) || ArrayBuffer.isView(value);

  const isBdataObject = value => Boolean(
    value &&
    typeof value === "object" &&
    !isSequence(value) &&
    typeof value.bdata === "string" &&
    typeof value.dtype === "string"
  );

  const decodeBdata = obj => {
    const binary = window.atob(obj.bdata);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    const buf = bytes.buffer;
    switch (obj.dtype) {
      case "f8": return new Float64Array(buf);
      case "f4": return new Float32Array(buf);
      case "i4": return new Int32Array(buf);
      case "i2": return new Int16Array(buf);
      case "i1": return new Int8Array(buf);
      case "u4": return new Uint32Array(buf);
      case "u2": return new Uint16Array(buf);
      case "u1": return new Uint8Array(buf);
      default: return null;
    }
  };

  const valuesEqual = (actual, expected) => {
    if (actual === expected) return true;
    if (actual === null || actual === undefined || expected === null || expected === undefined) {
      return (actual === null || actual === undefined) && (expected === null || expected === undefined);
    }
    if (isBdataObject(actual) && isBdataObject(expected)) {
      return (
        actual.dtype === expected.dtype &&
        actual.bdata === expected.bdata &&
        valuesEqual(actual.shape, expected.shape)
      );
    }
    if (isBdataObject(expected) && isSequence(actual)) {
      const decoded = decodeBdata(expected);
      return decoded !== null && valuesEqual(actual, decoded);
    }
    if (isBdataObject(actual) && isSequence(expected)) {
      const decoded = decodeBdata(actual);
      return decoded !== null && valuesEqual(decoded, expected);
    }
    if (typeof actual === "number" || typeof expected === "number") {
      const numA = Number(actual);
      const numB = Number(expected);
      if (Number.isNaN(numA) && Number.isNaN(numB)) return true;
      if (!Number.isFinite(numA) || !Number.isFinite(numB)) return false;
      return Math.abs(numA - numB) <= 1e-9 * Math.max(1, Math.abs(numA), Math.abs(numB));
    }
    if (isSequence(expected)) {
      if (!isSequence(actual) || actual.length !== expected.length) return false;
      for (let i = 0; i < expected.length; i++) {
        if (!valuesEqual(actual[i], expected[i])) return false;
      }
      return true;
    }
    if (typeof expected === "object") {
      if (typeof actual !== "object" || isSequence(actual)) return false;
      const expectedKeys = Object.keys(expected);
      const actualKeys = Object.keys(actual);
      if (expectedKeys.length !== actualKeys.length) return false;
      for (const key of expectedKeys) {
        if (!Object.prototype.hasOwnProperty.call(actual, key)) return false;
        if (!valuesEqual(actual[key], expected[key])) return false;
      }
      return true;
    }
    return String(actual) === String(expected);
  };

  const TRACE_COMPARE_FIELDS = ["type", "name", "x", "y", "z", "text", "customdata", "meta"];

  const verifyDisclosureCoherence = (plot, periodKey, hiddenCategories) => {
    const disclosures = document.querySelectorAll(`[data-chart-data="${plot.id}"]`);
    disclosures.forEach(disclosure => {
      disclosure.querySelectorAll("tbody tr").forEach(row => {
        const periodKind = row.dataset.periodKind || "";
        let matchesPeriod = true;
        if (periodKey !== null) {
          if (periodKey === "recent_30d") {
            matchesPeriod = periodKind === "recent_30d" || row.dataset.year === "recent_30d";
          } else if (periodKey === "all") {
            matchesPeriod = periodKind !== "recent_30d";
          } else {
            matchesPeriod = row.dataset.year === periodKey && periodKind !== "recent_30d";
          }
        }
        const expectedHidden = !matchesPeriod || hiddenCategories.has(row.dataset.category);
        if (Boolean(row.hidden) !== expectedHidden) {
          throw new Error("Accessible chart table does not match chart state");
        }
      });
    });
  };

  const verifyPlotCoherence = plot => {
    if (
      !plot ||
      !plot.isConnected ||
      !plot.id ||
      document.getElementById(plot.id) !== plot ||
      !runtime ||
      !runtime.isPlotReady(plot)
    ) {
      throw new Error("Chart not ready for export");
    }
    if (
      !plot._fullLayout ||
      !Number.isFinite(plot._fullLayout.width) ||
      plot._fullLayout.width <= 0 ||
      !Number.isFinite(plot._fullLayout.height) ||
      plot._fullLayout.height <= 0
    ) {
      throw new Error("Chart geometry unavailable for export");
    }
    let activePeriodKey = null;
    const viewsScript = document.getElementById(plot.id + "-years");
    if (viewsScript) {
      const card = plot.closest(".chart-container");
      const pressed = card && card.querySelector('[data-trend-year][aria-pressed="true"]');
      if (!pressed) throw new Error("Missing active chart period");
      const periodKey = pressed.dataset.trendYear;
      activePeriodKey = periodKey;
      if (plot.dataset.confirmedPeriod !== periodKey) {
        throw new Error("Chart period does not match selected control");
      }
      const views = JSON.parse(viewsScript.textContent);
      const view = views[periodKey];
      if (!view) throw new Error("Missing chart view data for selected period");
      const summary = card.querySelector("[data-trend-summary]");
      if (summary && typeof view.summary === "string" && summary.textContent !== view.summary) {
        throw new Error("Chart summary does not match selected period");
      }
      const mtdLegend = card.querySelector("[data-trend-mtd-legend]");
      if (mtdLegend && typeof view.hasMtd === "boolean" && Boolean(mtdLegend.hidden) !== !view.hasMtd) {
        throw new Error("Chart legend does not match selected period");
      }
      const expectedTraces = Array.isArray(view.data) ? view.data : [];
      const actualTraces = Array.isArray(plot.data) ? plot.data : [];
      if (actualTraces.length !== expectedTraces.length) {
        throw new Error("Chart traces do not match selected period");
      }
      for (let traceIdx = 0; traceIdx < expectedTraces.length; traceIdx++) {
        const expectedTrace = expectedTraces[traceIdx];
        const actualTrace = actualTraces[traceIdx];
        if (!actualTrace) {
          throw new Error("Chart trace missing for selected period");
        }
        for (const field of TRACE_COMPARE_FIELDS) {
          if (Object.prototype.hasOwnProperty.call(expectedTrace, field)) {
            if (!valuesEqual(actualTrace[field], expectedTrace[field])) {
              throw new Error("Chart data does not match selected period");
            }
          }
        }
      }
    }
    const hiddenCategories = new Set();
    const categoryButtons = document.querySelectorAll(`.category-toggle[aria-controls="${plot.id}"]`);
    categoryButtons.forEach(toggle => {
      const idx = Number(toggle.dataset.categoryIndex);
      const trace = Array.isArray(plot.data) ? plot.data[idx] : null;
      if (!trace) return;
      const actualVisible = trace.visible !== "legendonly" && trace.visible !== false;
      const pressedState = toggle.getAttribute("aria-pressed");
      if (pressedState !== String(actualVisible)) {
        throw new Error("Chart legend does not match trace visibility");
      }
      const fullTrace = Array.isArray(plot._fullData) ? plot._fullData[idx] : null;
      if (fullTrace) {
        const fullVisible = fullTrace.visible !== "legendonly" && fullTrace.visible !== false;
        if (pressedState !== String(fullVisible)) {
          throw new Error("Chart rendered trace does not match legend visibility");
        }
      }
      if (!actualVisible) {
        const nameEl = toggle.querySelector(".category-name");
        if (nameEl) hiddenCategories.add(nameEl.textContent);
      }
    });
    if (activePeriodKey !== null || categoryButtons.length > 0) {
      verifyDisclosureCoherence(plot, activePeriodKey, hiddenCategories);
    }
  };

  const waitForCharts = attempt => new Promise((resolve, reject) => {
    const evaluate = () => {
      const plots = resolveValidatedPlots();
      if (!plots) return { state: "invalid" };
      if (plots.some(plot => hasChartError(plot))) return { state: "error" };
      const allReady = plots.every(plot => Boolean(runtime && runtime.isPlotReady(plot)));
      return { state: allReady ? "ready" : "waiting" };
    };
    if (!isActive(attempt)) { reject(new Error("Print attempt cancelled")); return; }
    const initial = evaluate();
    if (initial.state === "invalid") { reject(new Error("Invalid or incomplete chart inventory")); return; }
    if (initial.state === "error") { reject(new Error("Chart not coherent for export")); return; }
    if (initial.state === "ready") { resolve(); return; }
    const check = () => {
      if (!isActive(attempt)) { cleanup(); reject(new Error("Print attempt cancelled")); return; }
      const next = evaluate();
      if (next.state === "invalid") { cleanup(); reject(new Error("Invalid or incomplete chart inventory")); return; }
      if (next.state === "error") { cleanup(); reject(new Error("Chart not coherent for export")); return; }
      if (next.state === "ready") { cleanup(); resolve(); }
    };
    const cleanup = () => {
      document.removeEventListener("dashboard-chart-ready", check);
      attempt.listeners = attempt.listeners.filter(entry => entry[2] !== check);
    };
    attempt.listeners.push([document, "dashboard-chart-ready", check]);
    document.addEventListener("dashboard-chart-ready", check);
  });

  button.addEventListener("click", async () => {
    if (activeAttempt) return;
    let abortReject;
    const abortPromise = new Promise((_, reject) => {
      abortReject = reject;
    });
    abortPromise.catch(() => {});

    const savedDisabled = new Map();
    lockableControls().forEach(control => {
      savedDisabled.set(control, Boolean(control.disabled));
    });

    const attempt = {
      id: ++attemptCounter,
      cancelled: false,
      dialogOpened: false,
      timer: null,
      listeners: [],
      snapshots: [],
      savedDisabled,
      abortPromise,
      abortReject,
    };
    activeAttempt = attempt;

    // Start the single master preparation deadline before announcing preparation.
    attempt.timer = window.setTimeout(() => {
      failAttempt(attempt, new Error("PDF preparation timed out"));
    }, PRINT_BUDGET_MS);

    button.disabled = true;
    savedDisabled.forEach((_wasDisabled, control) => {
      control.disabled = true;
    });
    button.setAttribute("aria-busy", "true");
    exportControl.classList.add("is-preparing");
    label.textContent = messages.preparing;
    status.classList.remove("is-error");
    status.textContent = messages.preparing;

    try {
      const preparation = { pending: [] };
      document.dispatchEvent(new CustomEvent('dashboard-prepare-print', { detail: preparation }));
      await raceAttempt(attempt, Promise.all(preparation.pending));
      await raceAttempt(attempt, waitForCharts(attempt));
      const plots = resolveValidatedPlots();
      if (!plots) {
        throw new Error("Invalid or incomplete chart inventory");
      }
      await raceAttempt(attempt, document.fonts.ready);
      for (const plot of plots) {
        if (!isActive(attempt)) return;
        verifyPlotCoherence(plot);
        const image = new Image();
        image.className = "pdf-chart";
        image.alt = plot.closest(".chart-container").getAttribute("aria-label") || "";
        const minWidth = Number(plot.dataset.minWidth) || 0;
        const exportWidth = Math.min(1600, Math.max(1000, Math.round(minWidth)));
        const src = await raceAttempt(
          attempt,
          Promise.resolve().then(() => Plotly.toImage(plot, {
            format: "svg", width: exportWidth, height: plot._fullLayout.height,
          }))
        );
        if (!isActive(attempt)) return;
        if (typeof src !== "string" || !src.startsWith("data:image/")) {
          throw new Error("Invalid exported chart image");
        }
        image.src = src;
        await raceAttempt(attempt, image.decode());
        if (!isActive(attempt)) return;
        verifyPlotCoherence(plot);
        attempt.snapshots.push(image);
        plot.after(image);
      }
      if (!isActive(attempt)) return;
      const finalPlots = resolveValidatedPlots();
      if (!finalPlots || finalPlots.length !== plots.length) {
        throw new Error("Chart inventory changed during PDF preparation");
      }
      for (let i = 0; i < plots.length; i++) {
        if (finalPlots[i] !== plots[i]) {
          throw new Error("Chart target replaced during PDF preparation");
        }
        verifyPlotCoherence(finalPlots[i]);
      }
      // Stop the preparation timer before handing control to the native print dialog.
      if (attempt.timer !== null) {
        window.clearTimeout(attempt.timer);
        attempt.timer = null;
      }
      attempt.dialogOpened = true;
      document.body.classList.add("pdf-prepared");
      status.textContent = "";
      window.print();
    } catch (error) {
      failAttempt(attempt, error);
    }
  });
})();
