(() => {
  const button = document.getElementById("save-pdf");
  const status = document.getElementById("pdf-export-status");
  if (!button || !status) return;
  const label = button.querySelector(".pdf-button-label");
  const exportControl = button.closest(".pdf-export");
  const yearButtons = document.querySelectorAll('[data-trend-year]');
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
  let busy = false;
  let snapshots = [];

  const restore = () => {
    document.body.classList.remove("pdf-prepared");
    snapshots.forEach(image => image.remove());
    snapshots = [];
    busy = false;
    button.disabled = false;
    yearButtons.forEach(item => { item.disabled = false; });
    button.removeAttribute("aria-busy");
    exportControl.classList.remove("is-preparing");
    label.textContent = messages.ready;
    status.classList.remove("is-error");
    status.textContent = "";
  };
  window.addEventListener("afterprint", () => {
    if (document.body.classList.contains("pdf-prepared")) {
      restore();
      button.focus({ preventScroll: true });
    }
  });

  const hasChartError = plot =>
    plot.dataset.periodError === "true" || plot.dataset.layoutDirty === "true";

  const verifyPlotCoherence = plot => {
    if (!plot || hasChartError(plot) || plot.dataset.pdfReady !== "true") {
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
    if (!viewsScript) return;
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
  };

  const waitForCharts = () => new Promise((resolve, reject) => {
    const checkFailed = () => resolveExpectedPlots().some(plot => plot && hasChartError(plot));
    const ready = () => {
      const plots = resolveExpectedPlots();
      return plots.every(
        plot => Boolean(plot && plot.classList.contains("js-plotly-plot") && plot.dataset.pdfReady === "true" && !hasChartError(plot))
      );
    };
    if (checkFailed()) { reject(new Error("Chart not coherent for export")); return; }
    if (ready()) { resolve(); return; }
    const check = () => {
      if (checkFailed()) { cleanup(); reject(new Error("Chart not coherent for export")); return; }
      if (ready()) { cleanup(); resolve(); }
    };
    const timer = window.setTimeout(() => {
      cleanup(); reject(new Error("Charts not ready"));
    }, 30000);
    const cleanup = () => {
      window.clearTimeout(timer);
      document.removeEventListener("dashboard-chart-ready", check);
    };
    document.addEventListener("dashboard-chart-ready", check);
  });

  button.addEventListener("click", async () => {
    if (busy) return;
    busy = true;
    button.disabled = true;
    yearButtons.forEach(item => { item.disabled = true; });
    button.setAttribute("aria-busy", "true");
    exportControl.classList.add("is-preparing");
    label.textContent = messages.preparing;
    status.classList.remove("is-error");
    status.textContent = messages.preparing;
    try {
      const preparation = { pending: [] };
      document.dispatchEvent(new CustomEvent('dashboard-prepare-print', { detail: preparation }));
      await Promise.all(preparation.pending);
      await waitForCharts();
      const plots = resolveExpectedPlots();
      if (plots.some(plot => !plot)) {
        throw new Error("Missing expected chart container");
      }
      await document.fonts.ready;
      for (const plot of plots) {
        verifyPlotCoherence(plot);
        const image = new Image();
        image.className = "pdf-chart";
        image.alt = plot.closest(".chart-container").getAttribute("aria-label") || "";
        const src = await Plotly.toImage(plot, {
          format: "svg", width: 1000, height: plot._fullLayout.height,
        });
        if (typeof src !== "string" || !src.startsWith("data:image/")) {
          throw new Error("Invalid exported chart image");
        }
        image.src = src;
        await image.decode();
        verifyPlotCoherence(plot);
        snapshots.push(image);
        plot.after(image);
      }
      plots.forEach(verifyPlotCoherence);
      document.body.classList.add("pdf-prepared");
      status.textContent = "";
      window.print();
    } catch (error) {
      restore();
      status.classList.add("is-error");
      status.textContent = messages.error;
      button.focus({ preventScroll: true });
    }
  });
})();
