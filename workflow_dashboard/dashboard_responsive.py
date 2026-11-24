"""Responsive disclosures enhance the readable, fully expanded report."""

RESPONSIVE_SCRIPT = """
<script>
(() => {
  const mobile = matchMedia('(max-width: 900px)');
  const toggle = document.getElementById('toggle-report-navigation');
  const list = document.querySelector('[data-tab-list="sections"]');
  const utilities = document.querySelector('.sidebar-utilities');
  const more = document.getElementById('toggle-supporting-metrics');
  const supporting = document.getElementById('supporting-metrics');
  let navigationOpen = false, metricsOpen = false;
  const apply = () => {
    toggle.hidden = !mobile.matches;
    const hideNavigation = mobile.matches && !navigationOpen;
    if (hideNavigation && (list.contains(document.activeElement) || utilities.contains(document.activeElement))) {
      toggle.focus({preventScroll: true});
    }
    list.hidden = utilities.hidden = hideNavigation;
    toggle.setAttribute('aria-expanded', String(!hideNavigation));
    more.hidden = !mobile.matches;
    supporting.hidden = mobile.matches && !metricsOpen;
    more.setAttribute('aria-expanded', String(!supporting.hidden));
    more.textContent = metricsOpen ? 'Fewer metrics' : 'More metrics';
  };
  toggle.addEventListener('click', () => { navigationOpen = !navigationOpen; apply(); });
  more.addEventListener('click', () => { metricsOpen = !metricsOpen; apply(); });
  list.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (!link || !mobile.matches || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    document.getElementById('current-report-section').textContent = link.textContent;
    navigationOpen = false;
    apply();
    requestAnimationFrame(() => {
      const heading = document.querySelector(link.hash + ' h1, ' + link.hash + ' h2');
      if (heading) { heading.tabIndex = -1; heading.focus({preventScroll: true}); }
    });
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && mobile.matches && navigationOpen && !document.querySelector('dialog[open]')) {
      navigationOpen = false; apply(); toggle.focus({preventScroll: true});
    }
  });
  const label = () => {
    const selected = list.querySelector('[aria-selected="true"]');
    if (selected) document.getElementById('current-report-section').textContent = selected.textContent;
  };
  new MutationObserver(label).observe(list, {subtree: true, attributes: true, attributeFilter: ['aria-selected']});
  mobile.addEventListener('change', apply);
  apply(); label();
})();
</script>
"""
