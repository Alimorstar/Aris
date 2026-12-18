(() => {
  const system = matchMedia('(prefers-color-scheme: dark)');
  let mode = 'light';
  try {
    mode = localStorage.getItem('aris-design-theme') || mode;
  } catch {}
  function apply() {
    const dark = mode === 'system' ? system.matches : mode === 'dark';
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    const button = document.getElementById('theme-toggle');
    if (button) {
      button.title = dark ? '切换到亮色' : '切换到暗色';
      button.setAttribute('aria-label', button.title);
      button.setAttribute('aria-pressed', String(dark));
    }
  }
  window.ArisTheme = {
    get mode() {
      return mode;
    },
    set(value) {
      mode = value;
      apply();
      try {
        localStorage.setItem('aris-design-theme', mode);
      } catch {}
    },
  };
  system.addEventListener('change', apply);
  document.addEventListener('DOMContentLoaded', apply);
  apply();
})();
