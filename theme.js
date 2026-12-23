// Applied before first paint to avoid a theme flash
try {
  const s = JSON.parse(localStorage.getItem('the_margin_state_v1') || '{}');
  for (const k of ['theme', 'font', 'size']) if (s[k]) document.documentElement.dataset[k] = s[k];
} catch (_) {}
