document.addEventListener('click', async event => {
  const button = event.target.closest('.category-toggle');
  if (!button) return;
  const plot = document.getElementById(button.getAttribute('aria-controls'));
  const visible = button.getAttribute('aria-pressed') === 'true';
  button.setAttribute('aria-pressed', String(!visible));
  await Plotly.restyle(plot, {visible: visible ? 'legendonly' : true}, [Number(button.dataset.categoryIndex)]);
  document.dispatchEvent(new CustomEvent('dashboard-chart-data-change', {detail: plot.id}));
});
