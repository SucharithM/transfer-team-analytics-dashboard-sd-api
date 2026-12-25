(() => {
  const source = document.getElementById("age-idle-action-data");
  const labelsSource = document.getElementById("age-idle-action-labels");
  const plotId = "plot-age-idle-action-matrix";
  const controls = document.getElementById("age-idle-action-controls");
  const drilldown = document.getElementById("age-idle-action-drilldown");
  const title = document.getElementById("age-idle-action-drilldown-title");
  const summary = document.getElementById("age-idle-action-drilldown-summary");
  const body = document.getElementById("age-idle-action-rows");
  const clear = document.getElementById("age-idle-action-clear");
  if (!controls || !drilldown || !title || !summary || !body || !clear) return;

  const buttons = Array.from(
    controls.querySelectorAll("[data-action-bucket]")
  );
  const labels = labelsSource ? JSON.parse(labelsSource.textContent) : {};
  const rows = source ? JSON.parse(source.textContent) : [];
  const scrollBehavior = () =>
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth";

  const scrollToElement = (element, afterScroll) => {
    window.requestAnimationFrame(() => {
      element.scrollIntoView({
        behavior: scrollBehavior(),
        block: "start",
      });
      if (afterScroll) afterScroll();
    });
  };

  const sortRows = (values) => values.slice().sort((left, right) =>
    right.idle_days - left.idle_days ||
    right.age_days - left.age_days ||
    left.record_id.localeCompare(right.record_id)
  );

  const appendCell = (row, value) => {
    const cell = document.createElement("td");
    cell.textContent = value;
    row.appendChild(cell);
  };

  const renderRows = (
    values,
    heading,
    activeBucket,
    scrollToDrilldown = false
  ) => {
    const selected = sortRows(values);
    body.replaceChildren();
    selected.forEach((record) => {
      const row = document.createElement("tr");
      appendCell(row, record.record_id);
      appendCell(row, record.item_label);
      appendCell(row, record.step_name);
      appendCell(row, `${record.age_label} days`);
      appendCell(row, `${record.idle_label} days`);
      appendCell(row, record.last_activity_at);
      body.appendChild(row);
    });
    buttons.forEach((button) => {
      button.setAttribute(
        "aria-pressed",
        button.dataset.actionBucket === activeBucket ? "true" : "false"
      );
    });
    title.textContent = heading;
    summary.textContent =
      `${selected.length.toLocaleString()} case${selected.length === 1 ? "" : "s"}`;
    drilldown.hidden = false;
    if (scrollToDrilldown) scrollToElement(drilldown);
  };

  const selectBucket = (button, scroll) => {
    const bucket = button.dataset.actionBucket;
    renderRows(
      rows.filter((record) => record.action_bucket === bucket),
      labels[bucket],
      bucket,
      scroll
    );
  };
  buttons.forEach((button) => {
    button.addEventListener("click", () => selectBucket(button, true));
    button.addEventListener("dashboard-select-action-group", () => selectBucket(button, false));
  });

  const boundPlots = new WeakSet();
  const bindPlotClick = () => {
    const plot = document.getElementById(plotId);
    if (!plot || typeof plot.on !== "function" || boundPlots.has(plot)) return;
    boundPlots.add(plot);
    let lastRealClickId = null;
    let lastRealClickTime = 0;
    plot.on("plotly_click", (event) => {
      const point = event.points && event.points[0];
      const packageId = point && point.customdata && point.customdata[0];
      if (!packageId) return;
      const packageIdStr = String(packageId);
      if (event.event) {
        const now = performance.now();
        if (packageIdStr === lastRealClickId && now - lastRealClickTime < 350) return;
        lastRealClickId = packageIdStr;
        lastRealClickTime = now;
      }
      const selected = rows.find(
        (record) => record.record_id === packageIdStr
      );
      if (selected) {
        renderRows([selected], "Selected case", selected.action_bucket);
      }
    });
  };
  bindPlotClick();
  document.addEventListener("dashboard-chart-ready", bindPlotClick);

  clear.addEventListener("click", () => {
    const activeButton =
      buttons.find(
        (button) => button.getAttribute("aria-pressed") === "true"
      ) || buttons.find((button) => !button.disabled);
    drilldown.hidden = true;
    body.replaceChildren();
    buttons.forEach((button) => button.setAttribute("aria-pressed", "false"));
    scrollToElement(controls, () => {
      if (activeButton) activeButton.focus({ preventScroll: true });
    });
  });
})();
