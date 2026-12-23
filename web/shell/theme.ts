import { renderDetail } from '../features/indicators/view';
import { $ } from '../core/dom';
import { showToast } from '../core/notifications';
import { state } from '../core/state';
import { renderQuadrantChart } from '../features/overview/regime';

function initTheme() {
  let savedTheme = localStorage.getItem('quantra_theme');
  if (!savedTheme) {
    savedTheme = 'dark'; // Institutional dark default
  }
  setTheme(savedTheme, false);

  $('theme-toggle').addEventListener('click', () => {
    const nextTheme = state.theme === 'dark' ? 'light' : 'dark';
    setTheme(nextTheme, false);
  });
}

function setTheme(theme: any, notify = true) {
  state.theme = theme;
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('quantra_theme', theme);

  if (window.electronAPI && window.electronAPI.saveSetting) {
    window.electronAPI.saveSetting('theme', theme).catch(() => {});
  }

  const icon = $('theme-icon');
  if (icon) {
    icon.setAttribute('data-lucide', theme === 'dark' ? 'sun' : 'moon');
    if (typeof lucide !== 'undefined') {
      try { lucide.createIcons({ root: document.querySelector('.view-section.active') || undefined }); } catch(e) {}
    }
  }

  // Redraw charts that depend on theme colors
  renderQuadrantChart(state.simActive ? state.simGrowth : undefined, state.simActive ? state.simInfl : undefined);
  renderDetail();

  if (notify) {
    showToast(`${theme === 'dark' ? 'Dark' : 'Light'} theme enabled`, theme === 'dark' ? 'moon' : 'sun');
  }
}

export { initTheme, setTheme };
