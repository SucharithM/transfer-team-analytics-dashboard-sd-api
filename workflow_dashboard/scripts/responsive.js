(() => {
  const mobile = matchMedia('(max-width: 900px), (max-height: 500px) and (pointer: coarse)');
  const mobileBar = document.getElementById('mobile-nav-bar');
  const toggle = document.getElementById('toggle-report-navigation');
  const backdrop = document.getElementById('mobile-nav-backdrop');
  const drawer = document.getElementById('report-navigation-drawer') || document.querySelector('.dashboard-sidebar');
  const drawerHeader = document.getElementById('drawer-header');
  const closeButton = document.getElementById('close-report-navigation');
  const list = document.querySelector('[data-tab-list="sections"]');
  const utilities = document.querySelector('.sidebar-utilities');
  const more = document.getElementById('toggle-supporting-metrics');
  const supporting = document.getElementById('supporting-metrics');
  const currentSection = document.getElementById('current-report-section');
  if (!toggle || !list || !utilities) return;

  let navigationOpen = false;
  let metricsOpen = false;

  const focusableInDrawer = () => {
    if (!drawer) return [];
    return Array.from(
      drawer.querySelectorAll(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
      )
    ).filter(el => !el.hidden && el.getClientRects().length > 0);
  };

  const apply = () => {
    const isMobile = mobile.matches;
    if (!isMobile) navigationOpen = false;
    if (mobileBar) mobileBar.hidden = !isMobile;
    toggle.hidden = !isMobile;
    const hideNavigation = isMobile && !navigationOpen;
    if (hideNavigation && drawer && drawer.contains(document.activeElement)) {
      toggle.focus({ preventScroll: true });
    }
    list.hidden = utilities.hidden = hideNavigation;
    if (drawerHeader) drawerHeader.hidden = hideNavigation || !isMobile;
    if (backdrop) backdrop.hidden = !isMobile || !navigationOpen;
    if (drawer) drawer.classList.toggle('is-drawer-open', isMobile && navigationOpen);
    toggle.setAttribute('aria-expanded', String(!hideNavigation));
    if (more && supporting) {
      more.hidden = !isMobile;
      supporting.hidden = isMobile && !metricsOpen;
      more.setAttribute('aria-expanded', String(!supporting.hidden));
      more.textContent = metricsOpen ? 'Fewer metrics' : 'More metrics';
    }
  };

  const closeDrawer = returnFocus => {
    if (!navigationOpen) return;
    navigationOpen = false;
    apply();
    if (returnFocus && mobile.matches) {
      toggle.focus({ preventScroll: true });
    }
  };

  toggle.addEventListener('click', () => {
    navigationOpen = !navigationOpen;
    apply();
    if (navigationOpen && mobile.matches) {
      if (drawer) drawer.scrollTop = 0;
      if (closeButton) closeButton.focus({ preventScroll: true });
    }
  });

  if (closeButton) {
    closeButton.addEventListener('click', () => closeDrawer(true));
  }
  if (backdrop) {
    backdrop.addEventListener('click', () => closeDrawer(true));
  }
  if (more) {
    more.addEventListener('click', () => {
      metricsOpen = !metricsOpen;
      apply();
    });
  }

  list.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (!link || !mobile.matches || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (currentSection) currentSection.textContent = link.textContent;
    navigationOpen = false;
    apply();
    requestAnimationFrame(() => {
      const heading = document.querySelector(link.hash + ' h1, ' + link.hash + ' h2');
      if (heading) {
        heading.tabIndex = -1;
        heading.focus({ preventScroll: true });
      }
    });
  });

  document.addEventListener('keydown', event => {
    if (!mobile.matches || !navigationOpen || document.querySelector('dialog[open]')) return;
    if (event.key === 'Escape' && !event.defaultPrevented) {
      closeDrawer(true);
      return;
    }
    if (event.key === 'Tab' && drawer) {
      const focusables = focusableInDrawer();
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey) {
        if (document.activeElement === first || !drawer.contains(document.activeElement)) {
          event.preventDefault();
          last.focus({ preventScroll: true });
        }
      } else if (document.activeElement === last || !drawer.contains(document.activeElement)) {
        event.preventDefault();
        first.focus({ preventScroll: true });
      }
    }
  });

  const closeForPrint = () => {
    if (navigationOpen) {
      navigationOpen = false;
      apply();
    }
  };
  window.addEventListener('beforeprint', closeForPrint);
  document.addEventListener('dashboard-prepare-print', closeForPrint);

  const label = () => {
    const selected = list.querySelector('[aria-selected="true"]');
    if (selected && currentSection) currentSection.textContent = selected.textContent;
  };
  new MutationObserver(label).observe(list, { subtree: true, attributes: true, attributeFilter: ['aria-selected'] });
  mobile.addEventListener('change', apply);
  apply();
  label();
})();

(() => {
  const SCROLLER_SELECTOR =
    '.table-scroll, .action-drilldown-scroll, .chart-data-scroll, .scrollable-chart, .risk-plot-scroll';
  const controllers = [];
  const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

  const enhanceScroller = scroller => {
    if (!scroller || (scroller.parentElement && scroller.parentElement.classList.contains('scroll-shell'))) {
      return;
    }
    const isChart =
      scroller.classList.contains('scrollable-chart') ||
      scroller.classList.contains('risk-plot-scroll');
    const shell = document.createElement('div');
    shell.className = 'scroll-shell';
    shell.dataset.scrollKind = isChart ? 'chart' : 'table';
    if (scroller.closest('#problem-rows-table') && scroller.classList.contains('table-scroll')) {
      shell.dataset.stickyLeft = 'true';
    }

    scroller.parentNode.insertBefore(shell, scroller);
    shell.appendChild(scroller);

    const indicator = document.createElement('div');
    indicator.className = 'scroll-indicator';
    indicator.hidden = true;
    indicator.setAttribute('aria-hidden', 'true');

    const track = document.createElement('div');
    track.className = 'scroll-track';
    const thumb = document.createElement('div');
    thumb.className = 'scroll-thumb';
    track.appendChild(thumb);

    const hint = document.createElement('span');
    hint.className = 'scroll-hint';
    const defaultHintText = () => (
      isChart
        ? 'Scroll chart →'
        : (matchMedia('(pointer: coarse)').matches ? 'Swipe to scroll →' : 'Scroll horizontally →')
    );
    hint.textContent = defaultHintText();

    indicator.appendChild(track);
    indicator.appendChild(hint);
    shell.appendChild(indicator);

    let rafId = 0;
    const sync = () => {
      rafId = 0;
      const cw = scroller.clientWidth;
      const sw = scroller.scrollWidth;
      const sl = scroller.scrollLeft;
      const ch = scroller.clientHeight;
      const sh = scroller.scrollHeight;
      const st = scroller.scrollTop;
      const maxX = Math.max(0, sw - cw);
      const hasX = cw > 0 && maxX > 2;
      const hasY = ch > 0 && sh - ch > 2;

      shell.classList.toggle('can-scroll-left', hasX && sl > 2);
      shell.classList.toggle('can-scroll-right', hasX && sl < maxX - 2);
      shell.classList.toggle('can-scroll-down', hasY && st < sh - ch - 2);
      indicator.hidden = !hasX;

      if (hasX) {
        const thumbPct = Math.max(18, Math.min(100, (cw / sw) * 100));
        const leftPct = maxX > 0 ? (sl / maxX) * (100 - thumbPct) : 0;
        thumb.style.setProperty('--scroll-thumb-width', thumbPct.toFixed(2) + '%');
        thumb.style.setProperty('--scroll-thumb-left', leftPct.toFixed(2) + '%');
        if (sl <= 2) {
          hint.textContent = defaultHintText();
        } else if (sl >= maxX - 2) {
          hint.textContent = '← Scroll back';
        } else {
          hint.textContent = '← Scroll →';
        }
      }
    };

    const scheduleSync = () => {
      if (rafId) return;
      rafId = requestAnimationFrame(sync);
    };

    let dragState = null;
    track.addEventListener('pointerdown', event => {
      if (event.pointerType === 'mouse' && event.button !== 0) return;
      const rect = track.getBoundingClientRect();
      const maxX = scroller.scrollWidth - scroller.clientWidth;
      if (rect.width <= 0 || maxX <= 0) return;

      if (event.target === thumb) {
        event.preventDefault();
        const thumbRect = thumb.getBoundingClientRect();
        dragState = {
          pointerId: event.pointerId,
          startX: event.clientX,
          startScrollLeft: scroller.scrollLeft,
          travel: Math.max(1, rect.width - thumbRect.width),
          maxX,
        };
        thumb.classList.add('is-dragging');
        if (typeof thumb.setPointerCapture === 'function') {
          try {
            thumb.setPointerCapture(event.pointerId);
          } catch (_) {}
        }
        return;
      }

      const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
      scroller.scrollTo({
        left: ratio * maxX,
        behavior: reducedMotion() ? 'instant' : 'smooth',
      });
    });

    thumb.addEventListener('pointermove', event => {
      if (!dragState || event.pointerId !== dragState.pointerId) return;
      const dx = event.clientX - dragState.startX;
      const next = dragState.startScrollLeft + (dx / dragState.travel) * dragState.maxX;
      scroller.scrollLeft = Math.max(0, Math.min(dragState.maxX, next));
    });

    const endDrag = event => {
      if (!dragState || event.pointerId !== dragState.pointerId) return;
      thumb.classList.remove('is-dragging');
      if (typeof thumb.releasePointerCapture === 'function') {
        try {
          thumb.releasePointerCapture(event.pointerId);
        } catch (_) {}
      }
      dragState = null;
    };
    thumb.addEventListener('pointerup', endDrag);
    thumb.addEventListener('pointercancel', endDrag);

    scroller.addEventListener('scroll', scheduleSync, { passive: true });

    const observedNodes = new WeakSet();
    let resizeObserver = null;
    if (typeof ResizeObserver !== 'undefined') {
      try {
        resizeObserver = new ResizeObserver(scheduleSync);
      } catch (_) {}
    }
    const observeNode = node => {
      if (!resizeObserver || !node || observedNodes.has(node)) return;
      observedNodes.add(node);
      try {
        resizeObserver.observe(node);
      } catch (_) {}
    };
    observeNode(scroller);
    observeNode(scroller.firstElementChild);
    observeNode(scroller.querySelector('.svg-container'));

    const initialPlot = scroller.querySelector('.plotly-graph-div');
    const plotId = initialPlot ? initialPlot.id : '';
    if (plotId || initialPlot) {
      const bindPlotSync = () => {
        const currentPlot = (plotId && document.getElementById(plotId)) || scroller.querySelector('.plotly-graph-div');
        if (!currentPlot || !scroller.contains(currentPlot)) return;
        observeNode(currentPlot);
        observeNode(currentPlot.querySelector('.svg-container'));
        if (typeof currentPlot.on === 'function' && !currentPlot.dataset.scrollSyncBound) {
          currentPlot.dataset.scrollSyncBound = 'true';
          currentPlot.on('plotly_afterplot', scheduleSync);
        }
      };
      bindPlotSync();
      document.addEventListener('dashboard-chart-ready', event => {
        if (!event.detail || !plotId || event.detail === plotId) {
          bindPlotSync();
          scheduleSync();
        }
      });
    }

    const drilldown = scroller.closest('.action-matrix-drilldown');
    if (drilldown) {
      new MutationObserver(scheduleSync).observe(drilldown, {
        attributes: true,
        attributeFilter: ['hidden'],
      });
      const tbody = scroller.querySelector('tbody');
      if (tbody) {
        new MutationObserver(scheduleSync).observe(tbody, { childList: true });
      }
    }

    const details = scroller.closest('details.chart-data');
    if (details) {
      details.addEventListener('toggle', scheduleSync);
    }

    controllers.push(scheduleSync);
  };

  document.querySelectorAll(SCROLLER_SELECTOR).forEach(enhanceScroller);

  const syncAll = () => controllers.forEach(fn => fn());
  document.addEventListener('dashboard-panel-change', () => requestAnimationFrame(syncAll));
  document.addEventListener('dashboard-chart-ready', syncAll);
  document.addEventListener('dashboard-chart-data-change', () => requestAnimationFrame(syncAll));
  window.addEventListener('resize', syncAll);
  window.addEventListener('afterprint', syncAll);
  requestAnimationFrame(syncAll);
})();

(() => {
  const coarse = matchMedia('(pointer: coarse)');
  const riskPlotId = 'plot-age-idle-action-matrix';
  const toolbar = document.getElementById('risk-zoom-toolbar');
  const zoomToggle = document.getElementById('toggle-risk-zoom');
  const zoomReset = document.getElementById('reset-risk-zoom');
  const riskFrame = toolbar ? toolbar.closest('.risk-chart-frame') : null;
  const relayoutBound = new WeakSet();

  let riskZoomEnabled = false;
  let riskInitialRanges = null;
  let riskHasZoomed = false;

  const captureRiskInitialRanges = plot => {
    if (riskInitialRanges || !plot || !plot._fullLayout) return;
    const xr = plot._fullLayout.xaxis && plot._fullLayout.xaxis.range;
    const yr = plot._fullLayout.yaxis && plot._fullLayout.yaxis.range;
    if (Array.isArray(xr) && xr.length === 2 && Array.isArray(yr) && yr.length === 2) {
      riskInitialRanges = { x: [xr[0], xr[1]], y: [yr[0], yr[1]] };
    }
  };

  const rangesDiffer = (actual, initial) => {
    if (!Array.isArray(actual) || actual.length !== 2 || !Array.isArray(initial)) return false;
    return (
      Math.abs(Number(actual[0]) - Number(initial[0])) > 1e-6 ||
      Math.abs(Number(actual[1]) - Number(initial[1])) > 1e-6
    );
  };

  const syncRiskToolbar = plot => {
    if (!toolbar || !zoomToggle || !zoomReset) return;
    const hasData = Boolean(plot && Array.isArray(plot.data) && plot.data.length > 0);
    const activeCoarse = coarse.matches && hasData;
    toolbar.hidden = !activeCoarse;
    zoomToggle.setAttribute('aria-pressed', String(activeCoarse && riskZoomEnabled));
    const labelEl = zoomToggle.querySelector('.risk-zoom-label');
    if (labelEl) {
      labelEl.textContent = riskZoomEnabled ? 'Done zooming' : 'Zoom chart';
    }
    if (riskFrame) {
      riskFrame.classList.toggle('is-zoom-enabled', activeCoarse && riskZoomEnabled);
    }
    zoomReset.hidden = !activeCoarse || (!riskZoomEnabled && !riskHasZoomed);
  };

  const bindRiskRelayout = plot => {
    if (!plot || typeof plot.on !== 'function' || relayoutBound.has(plot)) return;
    relayoutBound.add(plot);
    plot.on('plotly_relayout', () => {
      if (!riskInitialRanges || !plot._fullLayout) return;
      const xr = plot._fullLayout.xaxis && plot._fullLayout.xaxis.range;
      const yr = plot._fullLayout.yaxis && plot._fullLayout.yaxis.range;
      riskHasZoomed = rangesDiffer(xr, riskInitialRanges.x) || rangesDiffer(yr, riskInitialRanges.y);
      syncRiskToolbar(plot);
    });
  };

  const syncPlotTouchMode = plot => {
    if (!plot || !plot._fullLayout || typeof Plotly === 'undefined') return Promise.resolve();
    if (document.body.classList.contains('pdf-prepared')) return Promise.resolve();
    const isRisk = plot.id === riskPlotId;
    if (isRisk) {
      captureRiskInitialRanges(plot);
      bindRiskRelayout(plot);
    }

    let op = Promise.resolve();
    if (!coarse.matches) {
      if (plot.dataset.touchScrollLocked === 'true') {
        delete plot.dataset.touchScrollLocked;
        op = Plotly.relayout(plot, {
          dragmode: 'zoom',
          'xaxis.fixedrange': false,
          'yaxis.fixedrange': false,
        }).catch(() => {});
      }
      if (isRisk) {
        riskZoomEnabled = false;
        syncRiskToolbar(plot);
      }
      return op;
    }

    const shouldLock = !isRisk || !riskZoomEnabled;
    const fl = plot._fullLayout;
    if (shouldLock) {
      plot.dataset.touchScrollLocked = 'true';
      const alreadyLocked =
        fl.dragmode === false &&
        fl.xaxis && fl.xaxis.fixedrange === true &&
        fl.yaxis && fl.yaxis.fixedrange === true;
      if (!alreadyLocked) {
        op = Plotly.relayout(plot, {
          dragmode: false,
          'xaxis.fixedrange': true,
          'yaxis.fixedrange': true,
        }).catch(() => {});
      }
    } else {
      delete plot.dataset.touchScrollLocked;
      const alreadyUnlocked =
        fl.dragmode === 'zoom' &&
        fl.xaxis && fl.xaxis.fixedrange === false &&
        fl.yaxis && fl.yaxis.fixedrange === false;
      if (!alreadyUnlocked) {
        op = Plotly.relayout(plot, {
          dragmode: 'zoom',
          'xaxis.fixedrange': false,
          'yaxis.fixedrange': false,
        }).catch(() => {});
      }
    }
    if (isRisk) syncRiskToolbar(plot);
    return op;
  };

  const syncAllPlots = () => {
    document.querySelectorAll('.chart-container .js-plotly-plot').forEach(syncPlotTouchMode);
  };

  if (zoomToggle) {
    zoomToggle.addEventListener('click', () => {
      if (!coarse.matches) return;
      riskZoomEnabled = !riskZoomEnabled;
      syncPlotTouchMode(document.getElementById(riskPlotId));
    });
  }

  if (zoomReset) {
    zoomReset.addEventListener('click', () => {
      const plot = document.getElementById(riskPlotId);
      if (!plot || !riskInitialRanges || typeof Plotly === 'undefined') return;
      riskHasZoomed = false;
      Plotly.relayout(plot, {
        'xaxis.range': riskInitialRanges.x.slice(),
        'yaxis.range': riskInitialRanges.y.slice(),
      }).catch(() => {});
      syncRiskToolbar(plot);
    });
  }

  const relockRiskZoom = event => {
    if (!riskZoomEnabled) return;
    riskZoomEnabled = false;
    const op = syncPlotTouchMode(document.getElementById(riskPlotId));
    if (event && event.detail && Array.isArray(event.detail.pending)) {
      event.detail.pending.push(op);
    }
  };

  document.addEventListener('dashboard-panel-change', relockRiskZoom);
  document.addEventListener('dashboard-prepare-print', relockRiskZoom);
  window.addEventListener('beforeprint', relockRiskZoom);

  document.addEventListener('dashboard-chart-ready', event => {
    const plot = typeof event.detail === 'string' ? document.getElementById(event.detail) : null;
    if (plot) syncPlotTouchMode(plot);
    else syncAllPlots();
  });

  document.addEventListener('dashboard-chart-data-change', event => {
    const plot = typeof event.detail === 'string' ? document.getElementById(event.detail) : null;
    requestAnimationFrame(() => {
      if (plot) syncPlotTouchMode(plot);
      else syncAllPlots();
    });
  });

  coarse.addEventListener('change', syncAllPlots);
  syncAllPlots();
})();
