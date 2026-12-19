(() => {
  const source = document.getElementById("open-case-drilldown-data");
  const openCases = source ? JSON.parse(source.textContent) : [];

  const scrollBehavior = () =>
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth";

  const scrollToElement = (element, afterScroll) => {
    window.requestAnimationFrame(() => {
      element.scrollIntoView({
        behavior: scrollBehavior(),
        block: "nearest",
      });
      if (afterScroll) afterScroll();
    });
  };

  const sortCases = (values) => values.slice().sort((left, right) => {
    const leftAge = left.age_days === null ? -Infinity : left.age_days;
    const rightAge = right.age_days === null ? -Infinity : right.age_days;
    if (rightAge !== leftAge) return rightAge - leftAge;
    const leftIdle = left.idle_days === null ? -Infinity : left.idle_days;
    const rightIdle = right.idle_days === null ? -Infinity : right.idle_days;
    if (rightIdle !== leftIdle) return rightIdle - leftIdle;
    return left.record_id.localeCompare(right.record_id);
  });

  const appendCell = (row, value) => {
    const cell = document.createElement("td");
    cell.textContent = value;
    row.appendChild(cell);
  };

  // Evaluation Types table sorting and open-case drilldown
  (() => {
    const card = document.getElementById("evaluation-type-summary-table");
    if (!card) return;
    const table = card.querySelector(".evaluation-type-table");
    const tbody = table && table.querySelector("tbody");
    const sortButtons = Array.from(card.querySelectorAll(".table-sort-button"));
    const drilldown = document.getElementById("evaluation-type-drilldown");
    const title = document.getElementById("evaluation-type-drilldown-title");
    const summary = document.getElementById("evaluation-type-drilldown-summary");
    const rowsBody = document.getElementById("evaluation-type-drilldown-rows");
    const clearButton = document.getElementById("evaluation-type-drilldown-clear");
    const filterButtons = Array.from(card.querySelectorAll("[data-eval-filter]"));
    const backlogDays = (drilldown && drilldown.dataset.backlogDays) || "";
    let selectedType = null;

    const attrName = (key) => "data-sort-" + key;

    const sortTable = (key, type, direction) => {
      if (!tbody) return;
      const rows = Array.from(tbody.querySelectorAll("tr"));
      rows.sort((left, right) => {
        const rawLeft = left.getAttribute(attrName(key)) || "";
        const rawRight = right.getAttribute(attrName(key)) || "";
        if (type === "number") {
          const leftMissing = rawLeft === "";
          const rightMissing = rawRight === "";
          if (leftMissing && rightMissing) {
            return (left.getAttribute("data-sort-type") || "").localeCompare(
              right.getAttribute("data-sort-type") || ""
            );
          }
          if (leftMissing) return 1;
          if (rightMissing) return -1;
          const diff = Number(rawLeft) - Number(rawRight);
          if (diff !== 0) return direction === "ascending" ? diff : -diff;
        } else {
          const diff = rawLeft.localeCompare(rawRight);
          if (diff !== 0) return direction === "ascending" ? diff : -diff;
        }
        return (left.getAttribute("data-sort-type") || "").localeCompare(
          right.getAttribute("data-sort-type") || ""
        );
      });
      rows.forEach((row) => tbody.appendChild(row));
      sortButtons.forEach((button) => {
        const header = button.closest("th");
        if (!header) return;
        header.setAttribute(
          "aria-sort",
          button.dataset.sortKey === key ? direction : "none"
        );
      });
    };

    sortButtons.forEach((button) => {
      button.addEventListener("click", () => {
        const header = button.closest("th");
        const current = header ? header.getAttribute("aria-sort") : "none";
        const key = button.dataset.sortKey;
        const type = button.dataset.sortType;
        let next;
        if (current === "none") {
          next = type === "text" ? "ascending" : "descending";
        } else {
          next = current === "descending" ? "ascending" : "descending";
        }
        sortTable(key, type, next);
      });
    });

    if (!drilldown || !title || !summary || !rowsBody) return;

    const syncRowSelection = (activeType) => {
      if (!tbody) return;
      tbody.querySelectorAll("tr").forEach((row) => {
        const isSelected = activeType !== null && row.dataset.evalType === activeType;
        row.classList.toggle("is-selected", isSelected);
        const trigger = row.querySelector(".eval-type-trigger");
        if (trigger) trigger.setAttribute("aria-expanded", String(isSelected));
      });
    };

    const renderDrilldown = (evalType, filter, shouldScroll) => {
      const allTypeCases = openCases.filter((item) => item.evaluation_type === evalType);
      const backlogCases = allTypeCases.filter((item) => item.is_backlog);
      const chosenFilter = filter === "backlog" && backlogCases.length > 0 ? "backlog" : "all";
      const visible = sortCases(chosenFilter === "backlog" ? backlogCases : allTypeCases);
      selectedType = evalType;

      rowsBody.replaceChildren();
      visible.forEach((record) => {
        const row = document.createElement("tr");
        appendCell(row, record.record_id);
        appendCell(row, record.item_label);
        appendCell(row, record.step_name);
        appendCell(row, record.age_label);
        appendCell(row, record.idle_label);
        appendCell(row, record.last_activity_at);
        rowsBody.appendChild(row);
      });

      filterButtons.forEach((button) => {
        const mode = button.dataset.evalFilter;
        if (mode === "all") {
          button.textContent = `All open (${allTypeCases.length.toLocaleString()})`;
          button.disabled = allTypeCases.length === 0;
        } else {
          button.textContent = `Backlog (>${backlogDays} days) (${backlogCases.length.toLocaleString()})`;
          button.disabled = backlogCases.length === 0;
        }
        button.setAttribute("aria-pressed", String(mode === chosenFilter));
      });

      title.textContent = evalType;
      summary.textContent =
        chosenFilter === "backlog"
          ? `Showing ${visible.length.toLocaleString()} backlog case${visible.length === 1 ? "" : "s"} of ${allTypeCases.length.toLocaleString()} open`
          : `${visible.length.toLocaleString()} open case${visible.length === 1 ? "" : "s"} · ${backlogCases.length.toLocaleString()} in backlog`;
      drilldown.hidden = false;
      syncRowSelection(evalType);
      if (shouldScroll) scrollToElement(drilldown);
    };

    const closeDrilldown = (restoreFocus) => {
      const prevType = selectedType;
      selectedType = null;
      drilldown.hidden = true;
      rowsBody.replaceChildren();
      syncRowSelection(null);
      if (restoreFocus && prevType && tbody) {
        const trigger = Array.from(tbody.querySelectorAll(".eval-type-trigger")).find(
          (button) => button.dataset.evalType === prevType
        );
        if (trigger) trigger.focus({ preventScroll: true });
      }
    };

    if (tbody) {
      tbody.addEventListener("click", (event) => {
        const trigger = event.target.closest(".eval-type-trigger");
        if (trigger) {
          const type = trigger.dataset.evalType;
          if (selectedType === type) closeDrilldown(false);
          else renderDrilldown(type, "all", true);
          return;
        }
        if (window.getSelection && String(window.getSelection()).trim()) return;
        const row = event.target.closest('tr[data-clickable="true"]');
        if (!row) return;
        const type = row.dataset.evalType;
        if (selectedType === type) closeDrilldown(false);
        else renderDrilldown(type, "all", true);
      });
    }

    filterButtons.forEach((button) => {
      button.addEventListener("click", () => {
        if (!selectedType || button.disabled) return;
        renderDrilldown(selectedType, button.dataset.evalFilter, false);
      });
    });

    if (clearButton) {
      clearButton.addEventListener("click", () => closeDrilldown(true));
    }
  })();

  // Submission Activity staff-volume open-case drilldown
  (() => {
    const card = document.getElementById("staff-volume-card");
    if (!card) return;
    const plot = document.getElementById("plot-submitted-by-workload");
    const select = document.getElementById("staff-volume-inspect");
    const status = document.getElementById("staff-volume-status");
    const drilldown = document.getElementById("staff-volume-drilldown");
    const title = document.getElementById("staff-volume-drilldown-title");
    const summary = document.getElementById("staff-volume-drilldown-summary");
    const rowsBody = document.getElementById("staff-volume-drilldown-rows");
    const clearButton = document.getElementById("staff-volume-drilldown-clear");
    const filterButtons = Array.from(card.querySelectorAll("[data-staff-filter]"));
    if (!drilldown || !title || !summary || !rowsBody) return;
    const backlogDays = drilldown.dataset.backlogDays || "";
    let selectedOwner = null;

    const closeDrilldown = (restoreFocus) => {
      selectedOwner = null;
      drilldown.hidden = true;
      rowsBody.replaceChildren();
      if (select) select.value = "";
      if (status) status.textContent = "";
      if (restoreFocus && select) select.focus({ preventScroll: true });
    };

    const renderDrilldown = (owner, filter, shouldScroll) => {
      const allOwnerCases = openCases.filter((item) => item.owner === owner);
      if (!allOwnerCases.length) {
        selectedOwner = null;
        drilldown.hidden = true;
        rowsBody.replaceChildren();
        if (select) select.value = "";
        if (status) status.textContent = `All cases for ${owner} are completed`;
        return;
      }
      if (status) status.textContent = "";
      const backlogCases = allOwnerCases.filter((item) => item.is_backlog);
      const chosenFilter = filter === "backlog" && backlogCases.length > 0 ? "backlog" : "all";
      const visible = sortCases(chosenFilter === "backlog" ? backlogCases : allOwnerCases);
      selectedOwner = owner;
      if (select) select.value = owner;

      rowsBody.replaceChildren();
      visible.forEach((record) => {
        const row = document.createElement("tr");
        appendCell(row, record.record_id);
        appendCell(row, record.item_label);
        appendCell(row, record.step_name);
        appendCell(row, record.age_label);
        appendCell(row, record.idle_label);
        appendCell(row, record.last_activity_at);
        rowsBody.appendChild(row);
      });

      filterButtons.forEach((button) => {
        const mode = button.dataset.staffFilter;
        if (mode === "all") {
          button.textContent = `All open (${allOwnerCases.length.toLocaleString()})`;
          button.disabled = allOwnerCases.length === 0;
        } else {
          button.textContent = `Backlog (>${backlogDays} days) (${backlogCases.length.toLocaleString()})`;
          button.disabled = backlogCases.length === 0;
        }
        button.setAttribute("aria-pressed", String(mode === chosenFilter));
      });

      title.textContent = owner;
      summary.textContent =
        chosenFilter === "backlog"
          ? `Showing ${visible.length.toLocaleString()} backlog case${visible.length === 1 ? "" : "s"} of ${allOwnerCases.length.toLocaleString()} open`
          : `${visible.length.toLocaleString()} open case${visible.length === 1 ? "" : "s"} · ${backlogCases.length.toLocaleString()} in backlog`;
      drilldown.hidden = false;
      if (shouldScroll) scrollToElement(drilldown);
    };

    if (select) {
      select.addEventListener("change", () => {
        if (!select.value) closeDrilldown(false);
        else renderDrilldown(select.value, "all", true);
      });
    }

    let plotBound = false;
    const bindPlotClick = () => {
      if (plotBound || !plot || typeof plot.on !== "function") return;
      plotBound = true;
      plot.on("plotly_click", (event) => {
        const point = event.points && event.points[0];
        const owner = point && point.customdata && point.customdata[0];
        if (!owner) return;
        if (selectedOwner === String(owner)) closeDrilldown(false);
        else renderDrilldown(String(owner), "all", true);
      });
    };
    bindPlotClick();
    if (plot && !plotBound) {
      plot.addEventListener("dashboard-chart-ready", bindPlotClick, { once: true });
    }

    filterButtons.forEach((button) => {
      button.addEventListener("click", () => {
        if (!selectedOwner || button.disabled) return;
        renderDrilldown(selectedOwner, button.dataset.staffFilter, false);
      });
    });

    if (clearButton) {
      clearButton.addEventListener("click", () => closeDrilldown(true));
    }
  })();
})();
