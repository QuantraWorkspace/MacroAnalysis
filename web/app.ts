/// <reference path="./globals.d.ts" />
import './core/legacy-storage';   // first: moves saved state from the app's former storage keys
import { initAnalytics, renderAnalytics } from './features/analytics/dashboard';
import { renderAccuracy } from './features/calendar/accuracy';
import { initAnalysisModal } from './features/calendar/analysis-modal';
import { initCalendarPolling } from './features/calendar/feed';
import { initResearch } from './features/calendar/research';
import { calendarSurprise } from './features/calendar/surprise';
import { initCalendarControls, renderCalendar } from './features/calendar/view';
import { initErrorHandlers, showToast } from './core/notifications';
import { state } from './core/state';
import { connectService, initForecastControls } from './features/forecasts/forecasts';
import { initGoldControls, renderExogenous } from './features/gold/relative-value';
import { initTechnicalAnalysis } from './features/gold/technical';
import { initIndicatorControls, renderDetail, renderRows } from './features/indicators/view';
import { computeMacroCalculations, scoreContribution, summary } from './features/macro/calculations';
import { initCockpitControls, renderCockpit } from './features/overview/cockpit';
import { initWorldClocks } from './shell/clocks';
import { initNavigation, initShortcuts, registerViews, switchView } from './shell/navigation';
import { initDetails } from './shell/details';
import { initAlerts, runAlertCheck } from './features/alerts/center';
import { initFx, renderFx } from './features/fx/view';
import { initFed, renderFed } from './features/fed/view';
import { initMarkets, renderMarkets } from './features/markets/view';
import { initTrading, renderTrading } from './features/trading/view';
import { initPro, renderPro } from './features/pro/view';
import { initBackendStatus } from './data/backend';
import { loadGoldLive, onGoldLive } from './features/gold/live';
import { initRetryButtons } from './components/states';
import { initIcons } from './components/icons';
import { initResearchTerminal, openResearchTerminal } from './components/research-terminal';
import { initSourcePopup, openSourcePopup } from './components/source-popup';
import { initHomeStrip, renderHomeStrip } from './features/overview/home-strip';
import { initCommandBar } from './shell/command-bar';
import { initTableAlign } from './components/table-align';
import { initEventDay, openEventDay, renderNextEventCard } from './features/calendar/event-day';
import { deepLink, initTabs, onTabChange, selectTab } from './shell/tabs';
import { initTheme, setTheme } from './shell/theme';
import { updateAllTimestamps } from './shell/timestamps';
import { initWorkspace, loadWorkspace, renderWorkspace } from './features/workspace/workspace';

// Application composition: register views, initialize controls, then load data.
registerViews({
  cockpit: renderCockpit,
  observatory: () => { renderRows(); renderDetail(); },
  // Reuse cached calendar on nav; Refresh button / polling still force-fetch.
  calendar: () => { void renderCalendar(false); },
  exogenous: renderExogenous,
  fx: () => { void renderFx(); },
  fed: () => { void renderFed(); },
  markets: () => { void renderMarkets(); },
  trading: () => { void renderTrading(); },
  accuracy: () => { void renderAnalytics(); void renderAccuracy(); },
  pro: () => { void renderPro(); },
  workspace: () => { void renderWorkspace(); }
});

initIcons();
initSourcePopup();
initResearchTerminal({
  onViewReport: (eventId) => { void window.viewEventAnalysis(eventId); },
  onRetry: (eventId, opts) => { void window.analyzeEvent(eventId, opts); },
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
onTabChange((view, tab) => { if (view === 'cockpit' && (tab === 'regime' || tab === 'summary')) renderCockpit(); });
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
initFed();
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
  calendarSurprise, scoreContribution, runAlertCheck, openEventDay, selectTab, openSourcePopup, openResearchTerminal
};
