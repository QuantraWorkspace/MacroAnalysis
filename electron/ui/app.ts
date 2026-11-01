/// <reference path="./globals.d.ts" />
import { initAnalytics, renderAnalytics } from './modules/analytics/dashboard';
import { renderAccuracy } from './modules/calendar/accuracy';
import { initAnalysisModal } from './modules/calendar/analysis-modal';
import { initCalendarPolling } from './modules/calendar/feed';
import { initResearch } from './modules/calendar/research';
import { calendarSurprise } from './modules/calendar/surprise';
import { initCalendarControls, renderCalendar } from './modules/calendar/view';
import { initErrorHandlers, showToast } from './modules/core/notifications';
import { state } from './modules/core/state';
import { connectService, initForecastControls } from './modules/forecasts/forecasts';
import { initGoldControls, renderExogenous } from './modules/gold/relative-value';
import { initTechnicalAnalysis } from './modules/gold/technical';
import { initIndicatorControls, renderDetail, renderRows } from './modules/indicators/view';
import { computeMacroCalculations, scoreContribution, summary } from './modules/macro/calculations';
import { initCockpitControls, renderCockpit } from './modules/overview/cockpit';
import { initWorldClocks } from './modules/shell/clocks';
import { initNavigation, initShortcuts, registerViews, switchView } from './modules/shell/navigation';
import { initDetails } from './modules/shell/details';
import { initAlerts, runAlertCheck } from './modules/alerts/center';
import { initFx, renderFx } from './modules/fx/view';
import { initMarkets, renderMarkets } from './modules/markets/view';
import { initTrading, renderTrading } from './modules/trading/view';
import { initPro, renderPro } from './modules/pro/view';
import { initBackendStatus } from './modules/core/backend';
import { loadGoldLive, onGoldLive } from './modules/gold/live';
import { initRetryButtons } from './modules/core/states';
import { initSidebar } from './modules/shell/sidebar';
import { initHomeStrip, renderHomeStrip } from './modules/overview/home-strip';
import { initCommandBar } from './modules/shell/command-bar';
import { initTableAlign } from './modules/core/table-align';
import { initEventDay, openEventDay, renderNextEventCard } from './modules/calendar/event-day';
import { deepLink, initTabs, onTabChange, selectTab } from './modules/shell/tabs';
import { initTheme, setTheme } from './modules/shell/theme';
import { updateAllTimestamps } from './modules/shell/timestamps';
import { initWorkspace, loadWorkspace, renderWorkspace } from './modules/workspace/workspace';

// Application composition: register views, initialize controls, then load data.
registerViews({
  cockpit: renderCockpit,
  observatory: () => { renderRows(); renderDetail(); },
  calendar: () => { void renderCalendar(true); },
  exogenous: renderExogenous,
  fx: () => { void renderFx(); },
  markets: () => { void renderMarkets(); },
  trading: () => { void renderTrading(); },
  accuracy: () => { void renderAnalytics(); },
  pro: () => { void renderPro(); },
  workspace: () => { void renderWorkspace(); }
});

initErrorHandlers();
initBackendStatus();
initWorldClocks();
initShortcuts();
initAnalysisModal();
initResearch({ refreshAccuracy: renderAccuracy, renderPending: renderCalendar });
initCalendarPolling(() => { void renderCalendar(true); });
initTheme();
initDetails();
initTabs();
// The regime chart measures its container, so redraw it when its tab becomes visible.
onTabChange((view, tab) => { if (view === 'cockpit' && tab === 'regime') renderCockpit(); });
initNavigation();
initTechnicalAnalysis();
initCockpitControls();
initGoldControls();
initIndicatorControls();
initCalendarControls();
initWorkspace();
initAnalytics();
initForecastControls();

void renderCalendar();
renderCockpit();
renderExogenous();
renderRows();
renderDetail();
void connectService();
void loadWorkspace();
updateAllTimestamps();
initFx(() => switchView('fx'));
initMarkets();
initTrading();
initPro();
initCommandBar(switchView, selectTab);
initTableAlign();
initAlerts();
initEventDay();
renderNextEventCard();
initHomeStrip();
initRetryButtons();
initSidebar();
// The live gold bias (v2) comes from a feed: re-render its consumers once it lands.
onGoldLive(() => { renderHomeStrip(); renderCockpit(); if (state.view === 'exogenous') renderExogenous(); runAlertCheck(); });
void loadGoldLive();

// Deep links: #<view> or #<view>/<tab>, e.g. #cockpit/scorecard.
const link = deepLink();
if (link && document.getElementById(`view-${link.view}`)) {
  switchView(link.view);
  if (link.tab) selectTab(link.view, link.tab);
}

// Keep public actions used by inline buttons, diagnostics, and renderer checks.
window.showToast = showToast;
window.quantraTerminal = {
  renderHomeStrip,
  state, summary, computeMacroCalculations, setTheme, switchView, showToast,
  calendarSurprise, scoreContribution, runAlertCheck, openEventDay, selectTab
};
