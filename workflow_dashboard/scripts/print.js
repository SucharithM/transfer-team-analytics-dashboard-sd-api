(() => {
  const PRINT_BUDGET_MS = 30000;
  const button = document.getElementById("save-pdf");
  const status = document.getElementById("pdf-export-status");
  if (!button || !status) return;
  const label = button.querySelector(".pdf-button-label");
  const exportControl = button.closest(".pdf-export");
  const expectedPlotIds = Array.from(
    document.querySelectorAll(".chart-container .plotly-graph-div"),
    el => el.id
  ).filter(Boolean);
  const resolveExpectedPlots = () => expectedPlotIds.map(id => document.getElementById(id));
  const messagesSource = document.getElementById("pdf-export-messages");
  const messages = messagesSource ? JSON.parse(messagesSource.textContent) : {
    ready: "Save PDF / Print",
    preparing: "Preparing PDF...",
    error: "Unable to prepare PDF. Try again.",
  };

  let activeAttempt = null;
  let attemptCounter = 0;

  const isActive = attempt => Boolean(attempt && activeAttempt === attempt && !attempt.cancelled);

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
    if (activeAttempt && activeAttempt.dialogOpened && document.body.classList.contains("pdf-prepared")) {
      cleanupAttempt(activeAttempt);
      button.focus({ preventScroll: true });
    }
  });

  const hasChartError = plot =>
    plot.dataset.periodError === "true" || plot.dataset.layoutDirty === "true";

  const verifyPlotCoherence = plot => {
    if (!plot || !plot.isConnected || hasChartError(plot) || plot.dataset.pdfReady !== "true") {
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
    const viewsScript = document.getElementById(plot.id + "-years");
    if (viewsScript) {
      const card = plot.closest(".chart-container");
      const pressed = card && card.querySelector('[data-trend-year][aria-pressed="true"]');
      if (!pressed) throw new Error("Missing active chart period");
      const periodKey = pressed.dataset.trendYear;
      if (plot.dataset.confirmedPeriod && plot.dataset.confirmedPeriod !== periodKey) {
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
      if (expectedTraces.length > 0 && Array.isArray(expectedTraces[0].x)) {
        const expectedX = expectedTraces[0].x;
        const actualX = Array.isArray(actualTraces[0].x) ? actualTraces[0].x : null;
        if (
          !actualX ||
          actualX.length !== expectedX.length ||
          (expectedX.length > 0 &&
            (String(actualX[0]) !== String(expectedX[0]) ||
              String(actualX[actualX.length - 1]) !== String(expectedX[expectedX.length - 1])))
        ) {
          throw new Error("Chart data does not match selected period");
        }
      }
    }
    const categoryButtons = document.querySelectorAll(`.category-toggle[aria-controls="${plot.id}"]`);
    categoryButtons.forEach(toggle => {
      const idx = Number(toggle.dataset.categoryIndex);
      const trace = Array.isArray(plot.data) ? plot.data[idx] : null;
      if (!trace) return;
      const actualVisible = trace.visible !== "legendonly" && trace.visible !== false;
      if (toggle.getAttribute("aria-pressed") !== String(actualVisible)) {
        throw new Error("Chart legend does not match trace visibility");
      }
    });
  };

  const waitForCharts = attempt => new Promise((resolve, reject) => {
    const checkFailed = () => resolveExpectedPlots().some(plot => plot && hasChartError(plot));
    const ready = () => {
      const plots = resolveExpectedPlots();
      return plots.every(
        plot => Boolean(
          plot &&
          plot.isConnected &&
          plot.classList.contains("js-plotly-plot") &&
          plot.dataset.pdfReady === "true" &&
          !hasChartError(plot)
        )
      );
    };
    if (!isActive(attempt)) { reject(new Error("Print attempt cancelled")); return; }
    if (checkFailed()) { reject(new Error("Chart not coherent for export")); return; }
    if (ready()) { resolve(); return; }
    const check = () => {
      if (!isActive(attempt)) { cleanup(); reject(new Error("Print attempt cancelled")); return; }
      if (checkFailed()) { cleanup(); reject(new Error("Chart not coherent for export")); return; }
      if (ready()) { cleanup(); resolve(); }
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
      const plots = resolveExpectedPlots();
      if (plots.some(plot => !plot)) {
        throw new Error("Missing expected chart container");
      }
      await raceAttempt(attempt, document.fonts.ready);
      for (const plot of plots) {
        if (!isActive(attempt)) return;
        verifyPlotCoherence(plot);
        const image = new Image();
        image.className = "pdf-chart";
        image.alt = plot.closest(".chart-container").getAttribute("aria-label") || "";
        const src = await raceAttempt(
          attempt,
          Promise.resolve().then(() => Plotly.toImage(plot, {
            format: "svg", width: 1000, height: plot._fullLayout.height,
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
      plots.forEach(verifyPlotCoherence);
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
