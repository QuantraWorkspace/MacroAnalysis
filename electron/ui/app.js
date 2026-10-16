"use strict";
// @ts-nocheck
(() => {
    'use strict';
    // -------------------------------------------------------------------------
    // DOM HELPERS & GLOBAL CONSTANTS
    // -------------------------------------------------------------------------
    const $ = id => document.getElementById(id);
    const groups = ['Growth', 'Inflation', 'Employment', 'Monetary conditions'];
    // Global Application State
    const state = {
        view: 'calendar',
        theme: 'dark',
        group: 'All indicators',
        selected: 'cpi',
        cutoff: (typeof DATA !== 'undefined' && DATA.latest) ? DATA.latest.slice(0, 7) : '2026-08',
        history: 'all',
        years: '5',
        obsSearch: '',
        obsSortCol: 'name',
        obsSortAsc: true,
        scorecardSearch: '',
        scorecardGroup: 'all',
        calPeriod: 'today',
        calImpact: 'all',
        calUpcomingOnly: false,
        calReleasedOnly: false,
        calSearch: '',
        simGrowth: 0,
        simInfl: 0,
        simActive: false,
        playbookRegime: 'actual',
        exoSpreadShift: 0
    };
    const service = {
        connected: false,
        keyConfigured: false,
        csrf: '',
        model: '',
        busy: false,
        forecast: null
    };
    // -------------------------------------------------------------------------
    // FORMATTING & UTILITY FUNCTIONS
    // -------------------------------------------------------------------------
    const sanitizeEngineText = (str) => {
        if (typeof str !== 'string')
            return str || '';
        return str
            .replace(/\bgemini-[a-z0-9\.\-]+/gi, 'Intelligent Engine')
            .replace(/\bGoogle\s+Gemini\b/gi, 'Intelligent Engine')
            .replace(/\bGemini\s+AI\b/gi, 'Intelligent Engine')
            .replace(/\bGemini\b/gi, 'Intelligent Engine');
    };
    const dateLabel = d => {
        if (!d)
            return '—';
        try {
            return new Date(d + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' });
        }
        catch {
            return d;
        }
    };
    const number = (n, d = 2) => {
        if (n === null || n === undefined || isNaN(n))
            return '—';
        return Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
    };
    const monthShift = (d, n) => {
        const t = new Date(d + 'T00:00:00Z');
        t.setUTCDate(1);
        t.setUTCMonth(t.getUTCMonth() + n);
        return t.toISOString().slice(0, 10);
    };
    const fmt = (s, v) => number(v, s.decimals) + (s.unit.startsWith('%') ? '%' : '');
    const unitLabel = s => s.unit.startsWith('%') ? (s.unit === '%' ? 'rate' : s.unit.slice(2)) : s.unit;
    const changeUnit = s => s.unit.startsWith('%') ? 'pp' : s.unit === 'index' ? 'pts' : s.unit === 'thousand jobs' ? 'k jobs' : s.unit === 'million jobs' ? 'm jobs' : s.unit === '$ trillion' ? 'tn' : 'k units';
    const escape = x => String(x).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const clamp = (v, min = -10, max = 10) => Math.max(min, Math.min(max, v));
    const formatTimestamp = (isoOrDate) => {
        if (!isoOrDate)
            return 'Not yet updated';
        try {
            const d = new Date(isoOrDate);
            if (isNaN(d.getTime()))
                return String(isoOrDate);
            return new Intl.DateTimeFormat('en-US', {
                month: 'short',
                day: 'numeric',
                year: 'numeric',
                hour: '2-digit',
                minute: '2-digit',
                hour12: false
            }).format(d);
        }
        catch {
            return String(isoOrDate);
        }
    };
    function updateAllTimestamps() {
        const latestMacroTime = (typeof DATA !== 'undefined' && (DATA.refreshedAt || DATA.built)) || null;
        const formattedMacro = formatTimestamp(latestMacroTime);
        // 1. Masthead
        const elMast = $('masthead-updated-val');
        if (elMast)
            elMast.textContent = formattedMacro;
        // 2. Cockpit
        const elCockpit = $('cockpit-updated-val');
        if (elCockpit)
            elCockpit.textContent = formattedMacro;
        // 3. Exogenous FX Matrix
        const foreignTime = latestMacroTime;
        const elExo = $('exo-updated-val');
        if (elExo)
            elExo.textContent = formatTimestamp(foreignTime);
        // 4. Indicator Monitor
        const elObs = $('obs-updated-val');
        if (elObs)
            elObs.textContent = formattedMacro;
        // 5. Intelligent Forecast
        const elForecast = $('forecast-updated-val');
        if (elForecast) {
            if (service.forecast && service.forecast.generatedAt) {
                elForecast.textContent = formatTimestamp(service.forecast.generatedAt);
            }
            else {
                elForecast.textContent = 'Awaiting generation';
            }
        }
        // 6. Calendar Feed
        const elCal = $('cal-updated-val');
        if (elCal) {
            if (calendarData && calendarData.fetchedAt) {
                elCal.textContent = formatTimestamp(calendarData.fetchedAt);
            }
            else {
                elCal.textContent = 'Not yet refreshed';
            }
        }
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons();
            }
            catch (e) { }
        }
    }
    // -------------------------------------------------------------------------
    // TOASTIFY NOTIFICATIONS & SYSTEM ALERTS
    // -------------------------------------------------------------------------
    function getToastSvg(iconType) {
        switch (iconType) {
            case 'success':
            case 'check-circle':
            case 'check':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--bullish)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>`;
            case 'error':
            case 'alert-circle':
            case 'alert':
            case 'alert-triangle':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--bearish)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>`;
            case 'warning':
            case 'warn':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--neutral)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>`;
            case 'sparkles':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-purple)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"></path></svg>`;
            case 'refresh-cw':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg>`;
            case 'download':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>`;
            case 'sun':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--neutral)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"></circle><line x1="12" y1="1" x2="12" y2="3"></line><line x1="12" y1="21" x2="12" y2="23"></line><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line><line x1="1" y1="12" x2="3" y2="12"></line><line x1="21" y1="12" x2="23" y2="12"></line><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line></svg>`;
            case 'moon':
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path></svg>`;
            default:
                return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>`;
        }
    }
    function showToast(message, typeOrIcon = 'info', title) {
        message = sanitizeEngineText(message);
        if (title)
            title = sanitizeEngineText(title);
        let category = 'info';
        const low = (typeOrIcon || '').toLowerCase();
        const msgLow = (message || '').toLowerCase();
        if (low === 'success' || low === 'check-circle' || low === 'check') {
            category = 'success';
        }
        else if (low === 'error' || low === 'alert-circle' || low === 'alert' || low === 'alert-triangle') {
            category = 'error';
        }
        else if (low === 'warning' || low === 'warn') {
            category = 'warning';
        }
        else if (msgLow.includes('error') || msgLow.includes('fail') || msgLow.includes('reject') || msgLow.includes('denied')) {
            category = 'error';
        }
        else if (msgLow.includes('success') || msgLow.includes('updated') || msgLow.includes('exported') || msgLow.includes('completed')) {
            category = 'success';
        }
        const header = title || (category === 'error' ? 'System Error' :
            category === 'success' ? 'Success' :
                category === 'warning' ? 'Notice' : 'Terminal Update');
        const iconSvg = getToastSvg(typeOrIcon || category);
        const duration = category === 'error' ? 5500 : 3500;
        const toastifyFn = window.Toastify;
        if (typeof toastifyFn === 'function') {
            const toastHtml = `
        <div class="quantra-toast-inner">
          <div class="quantra-toast-icon">${iconSvg}</div>
          <div class="quantra-toast-body">
            <div class="quantra-toast-title">${escape(header)}</div>
            <div class="quantra-toast-msg">${escape(message)}</div>
          </div>
        </div>
      `;
            toastifyFn({
                text: toastHtml,
                duration: duration,
                gravity: 'top',
                position: 'right',
                stopOnFocus: true,
                close: true,
                escapeMarkup: false,
                className: `quantra-toast quantra-toast-${category}`,
                offset: { x: 20, y: 56 }
            }).showToast();
            return;
        }
        // Fallback if Toastify is not loaded yet
        const container = $('toast-container');
        if (!container)
            return;
        const toast = document.createElement('div');
        toast.className = `toast quantra-toast quantra-toast-${category}`;
        toast.innerHTML = `
      <div class="quantra-toast-inner">
        <div class="quantra-toast-icon">${iconSvg}</div>
        <div class="quantra-toast-body">
          <div class="quantra-toast-title">${escape(header)}</div>
          <div class="quantra-toast-msg">${escape(message)}</div>
        </div>
      </div>
    `;
        container.appendChild(toast);
        setTimeout(() => {
            toast.style.opacity = '0';
            toast.style.transform = 'translateY(-10px) scale(0.95)';
            toast.style.transition = 'all 0.25s ease';
            setTimeout(() => toast.remove(), 250);
        }, duration);
    }
    // -------------------------------------------------------------------------
    // THEME MANAGEMENT (Obsidian Dark & Platinum Light)
    // -------------------------------------------------------------------------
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
    function setTheme(theme, notify = true) {
        state.theme = theme;
        document.documentElement.setAttribute('data-theme', theme);
        localStorage.setItem('quantra_theme', theme);
        if (window.electronAPI && window.electronAPI.saveSetting) {
            window.electronAPI.saveSetting('theme', theme).catch(() => { });
        }
        const icon = $('theme-icon');
        if (icon) {
            icon.setAttribute('data-lucide', theme === 'dark' ? 'sun' : 'moon');
            if (typeof lucide !== 'undefined') {
                try {
                    lucide.createIcons();
                }
                catch (e) { }
            }
        }
        // Redraw charts that depend on theme colors
        renderQuadrantChart(state.simActive ? state.simGrowth : undefined, state.simActive ? state.simInfl : undefined);
        renderDetail();
        if (notify) {
            showToast(`${theme === 'dark' ? 'Dark' : 'Light'} theme enabled`, theme === 'dark' ? 'moon' : 'sun');
        }
    }
    // -------------------------------------------------------------------------
    // LIVE WORLD CLOCKS
    // -------------------------------------------------------------------------
    const nyClockFormatter = new Intl.DateTimeFormat('en-US', {
        timeZone: 'America/New_York',
        hour: '2-digit', minute: '2-digit', hour12: false
    });
    const londonClockFormatter = new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Europe/London',
        hour: '2-digit', minute: '2-digit', hour12: false
    });
    function updateWorldClocks() {
        const now = new Date();
        const utcHours = String(now.getUTCHours()).padStart(2, '0');
        const utcMinutes = String(now.getUTCMinutes()).padStart(2, '0');
        const elUtc = $('clock-utc');
        if (elUtc)
            elUtc.textContent = `${utcHours}:${utcMinutes}`;
        // New York (America/New_York)
        try {
            const nyTime = nyClockFormatter.format(now);
            const elNy = $('clock-ny');
            if (elNy)
                elNy.textContent = nyTime;
        }
        catch { }
        // London (Europe/London)
        try {
            const lonTime = londonClockFormatter.format(now);
            const elLon = $('clock-lon');
            if (elLon)
                elLon.textContent = lonTime;
        }
        catch { }
    }
    setInterval(updateWorldClocks, 1000);
    updateWorldClocks();
    // -------------------------------------------------------------------------
    // NAVIGATION & TAB SWITCHING
    // -------------------------------------------------------------------------
    // Sidebar order drives the keyboard shortcuts: key N opens the Nth item.
    const VIEW_META = {
        cockpit: { group: 'Macro', label: 'Overview', key: '1' },
        observatory: { group: 'Macro', label: 'Indicators', key: '2' },
        calendar: { group: 'Macro', label: 'Calendar', key: '3' },
        exogenous: { group: 'Gold', label: 'XAU/USD value', key: '4' },
        technical: { group: 'Gold', label: 'Technical analysis', key: '5' },
        accuracy: { group: 'Review', label: 'Accuracy', key: '6' },
        workspace: { group: 'Review', label: 'My workspace', key: '7' }
    };
    function switchView(targetView) {
        state.view = targetView;
        document.querySelectorAll('.nav-item').forEach(b => {
            const active = b.dataset.view === targetView;
            b.classList.toggle('active', active);
            if (active)
                b.setAttribute('aria-current', 'page');
            else
                b.removeAttribute('aria-current');
        });
        document.querySelectorAll('.view-section').forEach(sec => sec.classList.toggle('active', sec.id === `view-${targetView}`));
        const meta = VIEW_META[targetView];
        if (meta) {
            $('crumb-group').textContent = meta.group;
            $('crumb-page').textContent = meta.label;
        }
        if (targetView === 'cockpit')
            renderCockpit();
        if (targetView === 'exogenous')
            renderExogenous();
        if (targetView === 'observatory') {
            renderRows();
            renderDetail();
        }
        if (targetView === 'calendar')
            renderCalendar(true);
        if (targetView === 'accuracy')
            renderAnalytics();
        if (targetView === 'workspace')
            renderWorkspace();
        renderSourceStatus();
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons();
            }
            catch (e) { }
        }
    }
    function initNavigation() {
        document.querySelectorAll('.nav-item').forEach(btn => {
            btn.addEventListener('click', () => switchView(btn.dataset.view));
        });
        // The sidebar status opens the Data sources panel at the bottom of Overview.
        $('sidebar-status').addEventListener('click', () => {
            switchView('cockpit');
            const panel = document.querySelector('.source-health-panel');
            if (panel) {
                panel.open = true;
                panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        });
        // Keyboard Shortcuts (1-7 for views in sidebar order, R for refresh, T for theme, ? for help)
        document.addEventListener('keydown', e => {
            if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA')
                return;
            const shortcutView = Object.keys(VIEW_META).find(view => VIEW_META[view].key === e.key);
            if (shortcutView) {
                e.preventDefault();
                switchView(shortcutView);
            }
            if (e.key === 'r' || e.key === 'R') {
                if (!e.metaKey && !e.ctrlKey) {
                    e.preventDefault();
                    $('refresh').click();
                }
            }
            if (e.key === 't' || e.key === 'T') {
                if (!e.metaKey && !e.ctrlKey) {
                    e.preventDefault();
                    $('theme-toggle').click();
                }
            }
            if (e.key === '?') {
                e.preventDefault();
                openShortcutsModal();
            }
            if (e.key === 'Escape') {
                closeShortcutsModal();
                closeAnalysisModal();
            }
        });
    }
    // Shortcuts Modal
    function openShortcutsModal() {
        const m = $('shortcuts-modal');
        if (m)
            m.classList.add('open');
    }
    function closeShortcutsModal() {
        const m = $('shortcuts-modal');
        if (m)
            m.classList.remove('open');
    }
    let activeAnalysisEventId = null;
    let activeAnalysisHasResearch = false;
    let analysisModalRequest = 0;
    let exportingAnalysisFormat = null;
    function closeAnalysisModal() {
        const m = $('analysis-detail-modal');
        if (m)
            m.classList.remove('open');
        activeAnalysisEventId = null;
        activeAnalysisHasResearch = false;
        analysisModalRequest++;
        updateAnalysisExportButtons();
    }
    $('shortcuts-btn').addEventListener('click', openShortcutsModal);
    $('close-shortcuts-modal').addEventListener('click', closeShortcutsModal);
    $('shortcuts-modal').addEventListener('click', e => {
        if (e.target === $('shortcuts-modal'))
            closeShortcutsModal();
    });
    const closeAnalysisBtn = $('close-analysis-modal');
    if (closeAnalysisBtn)
        closeAnalysisBtn.addEventListener('click', closeAnalysisModal);
    const modalCloseBtn = $('modal-close-btn');
    if (modalCloseBtn)
        modalCloseBtn.addEventListener('click', closeAnalysisModal);
    const analysisModal = $('analysis-detail-modal');
    if (analysisModal) {
        analysisModal.addEventListener('click', e => {
            if (e.target === analysisModal)
                closeAnalysisModal();
        });
    }
    $('modal-export-excel-btn')?.addEventListener('click', () => exportAnalysis('xlsx'));
    $('modal-export-pdf-btn')?.addEventListener('click', () => exportAnalysis('pdf'));
    // -------------------------------------------------------------------------
    // COMPUTATION ENGINE: ENDOGENOUS & MACRO REGIMES
    // -------------------------------------------------------------------------
    function getLatestIndicatorPair(id) {
        const s = DATA.series.find(x => x.id === id);
        if (!s)
            return { curr: null, prev: null };
        const pts = s.points.filter(p => p[0].slice(0, 7) <= state.cutoff);
        if (!pts.length)
            return { curr: null, prev: null };
        const curr = pts[pts.length - 1][1];
        const prev = pts.length > 1 ? pts[pts.length - 2][1] : null;
        return { curr, prev };
    }
    function computeMacroCalculations() {
        const list = [];
        // 1. Growth Group
        const ism = getLatestIndicatorPair('ism');
        if (ism.curr !== null) {
            const score = clamp((ism.curr - 50.0) / 1.5);
            list.push({
                id: 'ism', group: 'Growth', name: 'Manufacturing PMI',
                val: ism.curr, score, unit: 'index',
                state: ism.curr >= 50 ? 'Expansion' : 'Contraction',
                comment: `ISM Manufacturing at ${number(ism.curr, 1)} (50-mark is baseline breakeven).`
            });
        }
        const services = getLatestIndicatorPair('services');
        if (services.curr !== null) {
            const score = clamp((services.curr - 50.0) / 1.5);
            list.push({
                id: 'services', group: 'Growth', name: 'Services PMI',
                val: services.curr, score, unit: 'index',
                state: services.curr >= 50 ? 'Expansion' : 'Contraction',
                comment: `Services PMI at ${number(services.curr, 1)} represents over 70% of US GDP.`
            });
        }
        const gdp = getLatestIndicatorPair('gdp');
        if (gdp.curr !== null) {
            const score = clamp((gdp.curr - 2.0) * 2.0);
            list.push({
                id: 'gdp', group: 'Growth', name: 'Real GDP Growth',
                val: gdp.curr, score, unit: '% annualized',
                state: gdp.curr >= 2.0 ? 'Above Potential' : 'Below Potential',
                comment: `Headline US GDP annualized at ${number(gdp.curr, 1)}%. Trend potential is ~1.8-2.0%.`
            });
        }
        const sentiment = getLatestIndicatorPair('sentiment');
        if (sentiment.curr !== null) {
            const score = clamp((sentiment.curr - 65.0) / 4.0);
            list.push({
                id: 'sentiment', group: 'Growth', name: 'Consumer Sentiment',
                val: sentiment.curr, score, unit: 'index',
                state: sentiment.curr >= 65 ? 'Optimistic' : 'Subdued',
                comment: `Univ of Michigan Consumer Sentiment index at ${number(sentiment.curr, 1)}.`
            });
        }
        const permits = getLatestIndicatorPair('permits');
        if (permits.curr !== null) {
            const score = clamp((permits.curr - 1450.0) / 40.0);
            list.push({
                id: 'permits', group: 'Growth', name: 'Building Permits',
                val: permits.curr, score, unit: 'k units',
                state: permits.curr >= 1450 ? 'Healthy Housing' : 'Cooling Construction',
                comment: `Housing permits annualized at ${number(permits.curr, 0)}k units. Premier leading cycle indicator.`
            });
        }
        // 2. Inflation Group
        const cpi = getLatestIndicatorPair('cpi');
        if (cpi.curr !== null) {
            const score = clamp((cpi.curr - 2.0) * 3.0);
            list.push({
                id: 'cpi', group: 'Inflation', name: 'Headline CPI',
                val: cpi.curr, score, unit: '% YoY',
                state: cpi.curr >= 3.0 ? 'Elevated Inflation' : cpi.curr >= 2.0 ? 'Near Target' : 'Sub-target',
                comment: `Headline consumer prices running at ${number(cpi.curr, 2)}% YoY (Fed target is 2.0%).`
            });
        }
        const core_cpi = getLatestIndicatorPair('core_cpi');
        if (core_cpi.curr !== null) {
            const score = clamp((core_cpi.curr - 2.0) * 3.0);
            list.push({
                id: 'core_cpi', group: 'Inflation', name: 'Core CPI (ex-Food/Energy)',
                val: core_cpi.curr, score, unit: '% YoY',
                state: core_cpi.curr >= 3.0 ? 'Sticky Core' : 'Contained Core',
                comment: `Core CPI at ${number(core_cpi.curr, 2)}% YoY. Core price pressures determine monetary stance.`
            });
        }
        const ppi = getLatestIndicatorPair('ppi');
        if (ppi.curr !== null) {
            const score = clamp((ppi.curr - 2.0) * 1.8);
            list.push({
                id: 'ppi', group: 'Inflation', name: 'Producer Prices (PPI)',
                val: ppi.curr, score, unit: '% YoY',
                state: ppi.curr >= 5.0 ? 'Severe Pipeline Costs' : 'Moderate Pipeline',
                comment: `Finished Goods PPI at ${number(ppi.curr, 2)}% YoY. Upstream pricing feeds consumer prices.`
            });
        }
        const core_ppi = getLatestIndicatorPair('core_ppi');
        if (core_ppi.curr !== null) {
            const score = clamp((core_ppi.curr - 2.0) * 2.5);
            list.push({
                id: 'core_ppi', group: 'Inflation', name: 'Core PPI',
                val: core_ppi.curr, score, unit: '% YoY',
                state: core_ppi.curr >= 3.5 ? 'Pipeline Sticky' : 'Normal',
                comment: `Core Producer Prices at ${number(core_ppi.curr, 2)}% YoY.`
            });
        }
        // 3. Employment Group
        const jobs = getLatestIndicatorPair('jobs');
        if (jobs.curr !== null) {
            const score = clamp((jobs.curr - 110.0) / 15.0);
            list.push({
                id: 'jobs', group: 'Employment', name: 'Monthly Payroll Change',
                val: jobs.curr, score, unit: 'k jobs',
                state: jobs.curr >= 150 ? 'Robust Hiring' : jobs.curr >= 100 ? 'Steady Labor' : 'Cooling Labor',
                comment: `Monthly addition of ${jobs.curr >= 0 ? '+' : ''}${number(jobs.curr, 0)}k jobs (breakeven is ~100k-120k).`
            });
        }
        // 4. Monetary Group
        const m2 = getLatestIndicatorPair('m2');
        if (m2.curr !== null) {
            const score = clamp((m2.curr - 4.5) * 1.6);
            list.push({
                id: 'm2', group: 'Monetary', name: 'M2 Money Supply',
                val: m2.curr, score, unit: '% YoY',
                state: m2.curr >= 6.0 ? 'Expansionary Liquidity' : 'Neutral Liquidity',
                comment: `M2 money supply growing at ${number(m2.curr, 2)}% YoY.`
            });
        }
        const ff = getLatestIndicatorPair('fedfunds');
        if (ff.curr !== null) {
            const score = clamp((ff.curr - 2.25) * 2.2);
            list.push({
                id: 'fedfunds', group: 'Monetary', name: 'Effective Fed Funds',
                val: ff.curr, score, unit: '%',
                state: ff.curr >= 3.0 ? 'Restrictive Policy' : 'Neutral Policy',
                comment: `Fed policy rate at ${number(ff.curr, 2)}%. Anchor of global borrowing hurdle.`
            });
        }
        const t10 = getLatestIndicatorPair('treasury');
        if (t10.curr !== null) {
            const score = clamp((t10.curr - 2.5) * 2.4);
            list.push({
                id: 'treasury', group: 'Monetary', name: '10Y Treasury Yield',
                val: t10.curr, score, unit: '%',
                state: t10.curr >= 4.0 ? 'High Yield Term Premium' : 'Moderate Yield',
                comment: `10Y benchmark yield at ${number(t10.curr, 2)}%. Core anchor of international capital flows.`
            });
        }
        const fedassets = getLatestIndicatorPair('fedassets');
        if (fedassets.curr !== null) {
            const score = clamp((7.5 - fedassets.curr) * 2.5);
            list.push({
                id: 'fedassets', group: 'Monetary', name: 'Federal Reserve Balance Sheet',
                val: fedassets.curr, score, unit: '$ trillion',
                state: fedassets.curr < 7.5 ? 'Active QT Runoff' : 'Expanded Assets',
                comment: `Total Fed assets at $${number(fedassets.curr, 2)}T. QT balance sheet runoff drains liquidity.`
            });
        }
        // Group aggregations
        const gScores = list.filter(x => x.group === 'Growth').map(x => x.score);
        const iScores = list.filter(x => x.group === 'Inflation').map(x => x.score);
        const eScores = list.filter(x => x.group === 'Employment').map(x => x.score);
        const mScores = list.filter(x => x.group === 'Monetary').map(x => x.score);
        const actualGrowthAvg = gScores.length ? gScores.reduce((a, b) => a + b, 0) / gScores.length : 0;
        const actualInflAvg = iScores.length ? iScores.reduce((a, b) => a + b, 0) / iScores.length : 0;
        const actualEmpAvg = eScores.length ? eScores.reduce((a, b) => a + b, 0) / eScores.length : 0;
        const actualMonAvg = mScores.length ? mScores.reduce((a, b) => a + b, 0) / mScores.length : 0;
        // Use simulated growth/inflation if simulator active
        const growthAvg = state.simActive ? state.simGrowth : actualGrowthAvg;
        const inflAvg = state.simActive ? state.simInfl : actualInflAvg;
        const empAvg = actualEmpAvg;
        const monAvg = actualMonAvg;
        const netScore = (growthAvg * 0.25 + inflAvg * 0.35 + empAvg * 0.20 + monAvg * 0.20) * 10.0;
        let stance = 'NEUTRAL / BALANCED';
        let stanceDesc = 'Macro factors are in equilibrium; range-bound conditions predominate.';
        let stancePill = 'bg-neutral';
        let cardClass = 'neutral';
        if (netScore >= 45) {
            stance = 'AGGRESSIVELY HAWKISH';
            stanceDesc = 'High inflation, restrictive policy and resilient labor provide maximum USD tailwind.';
            stancePill = 'bg-bullish';
            cardClass = 'bullish';
        }
        else if (netScore >= 15) {
            stance = 'MODERATELY HAWKISH';
            stanceDesc = 'Persistent price pressures and high yields maintain an attractive USD carry advantage.';
            stancePill = 'bg-bullish';
            cardClass = 'bullish';
        }
        else if (netScore <= -45) {
            stance = 'AGGRESSIVELY DOVISH';
            stanceDesc = 'Severe growth contraction and disinflation necessitate rapid rate cuts; bearish USD.';
            stancePill = 'bg-bearish';
            cardClass = 'bearish';
        }
        else if (netScore <= -15) {
            stance = 'MODERATELY DOVISH';
            stanceDesc = 'Cooling economic momentum and receding inflation point to policy easing.';
            stancePill = 'bg-bearish';
            cardClass = 'bearish';
        }
        // Macro Regime Classification
        let regimeId = 'reflation';
        let regimeName = 'Reflation / Boom';
        let regimeDesc = 'Both economic growth momentum and inflation pressures are expanding concurrently.';
        let regimePill = 'bg-bullish';
        if (growthAvg >= 0 && inflAvg >= 0) {
            regimeId = 'reflation';
            regimeName = 'Q1: Reflation / Expansion';
            regimeDesc = 'Synchronized acceleration: manufacturing & services expanding alongside active pricing power.';
            regimePill = 'bg-bullish';
        }
        else if (growthAvg < 0 && inflAvg >= 0) {
            regimeId = 'stagflation';
            regimeName = 'Q2: Stagflation / Late-Cycle';
            regimeDesc = 'Growth is decelerating below potential while upstream input costs and inflation remain sticky.';
            regimePill = 'bg-bearish';
        }
        else if (growthAvg < 0 && inflAvg < 0) {
            regimeId = 'deflation';
            regimeName = 'Q3: Deflation / Contraction';
            regimeDesc = 'Contractionary pressures: both economic activity and price growth are declining.';
            regimePill = 'bg-purple';
        }
        else {
            regimeId = 'goldilocks';
            regimeName = 'Q4: Goldilocks / Disinflation';
            regimeDesc = 'Growth continues expanding while inflation normalizes back toward central bank target.';
            regimePill = 'bg-cyan';
        }
        return {
            netScore: Math.round(netScore * 10) / 10,
            stance,
            stanceDesc,
            stancePill,
            cardClass,
            growthAvg: Math.round(growthAvg * 10) / 10,
            inflAvg: Math.round(inflAvg * 10) / 10,
            actualGrowthAvg: Math.round(actualGrowthAvg * 10) / 10,
            actualInflAvg: Math.round(actualInflAvg * 10) / 10,
            empAvg: Math.round(empAvg * 10) / 10,
            monAvg: Math.round(monAvg * 10) / 10,
            regimeId,
            regimeName,
            regimeDesc,
            regimePill,
            indicators: list
        };
    }
    // -------------------------------------------------------------------------
    // VIEW 1: TRADER COCKPIT
    // -------------------------------------------------------------------------
    const terminalInsights = { gold: null, technical: null };
    let workspaceData = null;
    let pendingJournalSnapshot = '';
    let workspaceSnapshots = [];
    const remindedReleases = new Set();
    try {
        JSON.parse(localStorage.getItem('quantra_release_reminders') || '[]').forEach(id => remindedReleases.add(id));
    }
    catch { }
    async function workspaceRequest(payload) {
        const result = window.electronAPI
            ? await (payload ? window.electronAPI.saveWorkspace(payload) : window.electronAPI.getWorkspace())
            : payload ? await (await fetch('/api/workspace', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Macro-Token': (await (await fetch('/api/status')).json()).csrf }, body: JSON.stringify(payload) })).json()
                : await (await fetch('/api/workspace')).json();
        if (result.error)
            throw new Error(result.error);
        return result;
    }
    function renderWatchlist() {
        const container = $('watchlist-content');
        if (!container)
            return;
        if (!workspaceData) {
            container.textContent = 'Loading your saved watchlist…';
            return;
        }
        const preferences = workspaceData.preferences;
        const rows = preferences.indicators.map(id => DATA.series.find(s => s.id === id)).filter(Boolean);
        const gold = terminalInsights.gold;
        container.innerHTML = `<div class="watchlist-grid">${rows.map(s => { const r = summary(s); return `<button class="watchlist-card" data-watch-indicator="${escape(s.id)}"><span>${escape(s.name)}</span><strong>${r.last ? escape(fmt(s, r.last[1])) : '—'}</strong><small>${r.last ? escape(dateLabel(r.last[0])) : 'No data at cutoff'} · ${r.delta === null || r.delta === undefined ? 'No comparison' : escape(deltaLabel(s, r.delta))}</small>${sourceBadge(s)}</button>`; }).join('')}<button class="watchlist-card" id="watch-gold"><span>Gold · XAU/USD</span><strong>${gold && gold.timeframe === preferences.goldTimeframe ? number(gold.candles.at(-1)?.close) : 'Open chart'}</strong><small>Saved timeframe ${escape(preferences.goldTimeframe)} · indicative USD / oz</small><span class="source-status">${gold && gold.timeframe === preferences.goldTimeframe ? gold.stale ? 'Stale feed' : 'Latest received candle' : 'Chart opens on saved timeframe'}</span></button></div><p class="accuracy-note">Macro readings follow cutoff ${escape(state.cutoff)}. Gold uses the connected feed. Release reminders: ${preferences.releaseAlertMinutes ? `${preferences.releaseAlertMinutes} minutes before high-impact releases while the app is open` : 'off'}.</p><button id="configure-watchlist" class="btn-secondary">Manage watchlist & journal</button>`;
        container.querySelectorAll('[data-watch-indicator]').forEach(button => button.addEventListener('click', () => { state.selected = button.dataset.watchIndicator; switchView('observatory'); }));
        $('watch-gold').addEventListener('click', () => { if ($('ta-timeframe').value !== preferences.goldTimeframe) {
            $('ta-timeframe').value = preferences.goldTimeframe;
            $('ta-timeframe').dispatchEvent(new Event('change'));
        } switchView('technical'); });
        $('configure-watchlist').addEventListener('click', () => switchView('workspace'));
    }
    function checkReleaseReminders() {
        const minutes = workspaceData?.preferences.releaseAlertMinutes;
        if (!minutes || !calendarData?.events || calendarData.stale || calendarData.error)
            return;
        if (Date.now() - Date.parse(calendarData.fetchedAt) > 60 * 60000)
            return;
        for (const event of calendarData.events) {
            const remaining = Date.parse(event.date) - Date.now();
            if (!event.timeKnown || event.impact !== 'High' || remaining <= 0 || remaining > minutes * 60000 || remindedReleases.has(event.id))
                continue;
            remindedReleases.add(event.id);
            showToast(`${event.title} · in ${Math.ceil(remaining / 60000)} minutes`, 'info', 'Release reminder');
            try {
                localStorage.setItem('quantra_release_reminders', JSON.stringify([...remindedReleases].slice(-200)));
            }
            catch { }
        }
    }
    setInterval(checkReleaseReminders, 30000);
    async function loadWorkspace() {
        try {
            workspaceData = await workspaceRequest();
            renderWatchlist();
            checkReleaseReminders();
        }
        catch (error) {
            $('watchlist-content').textContent = `Watchlist unavailable: ${error.message}`;
        }
    }
    const datetimeInput = iso => {
        const date = iso ? new Date(iso) : new Date();
        return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 23);
    };
    async function renderWorkspace() {
        const container = $('workspace-content');
        container.textContent = 'Loading saved preferences and paper trades…';
        try {
            workspaceData = await workspaceRequest();
            const analytics = window.electronAPI ? await window.electronAPI.getAnalytics() : await (await fetch('/api/analytics')).json();
            workspaceSnapshots = analytics.error ? [] : analytics.technical.events;
            const preferences = workspaceData.preferences;
            container.innerHTML = `<section class="workspace-section"><h3>Saved watchlist</h3><form id="watchlist-form"><fieldset class="watchlist-picker"><legend>Macro indicators</legend>${DATA.series.map(s => `<label><input type="checkbox" name="watchIndicator" value="${escape(s.id)}" ${preferences.indicators.includes(s.id) ? 'checked' : ''}>${escape(s.name)}</label>`).join('')}</fieldset><div class="workspace-fields"><label>Gold chart timeframe<select id="workspace-gold-timeframe">${['5m', '15m', '1h', '4h', '1d'].map(tf => `<option value="${tf}" ${tf === preferences.goldTimeframe ? 'selected' : ''}>${tf}</option>`).join('')}</select></label><label>High-impact release reminders<select id="workspace-release-alert">${[0, 5, 15, 30, 60].map(minutes => `<option value="${minutes}" ${minutes === preferences.releaseAlertMinutes ? 'selected' : ''}>${minutes ? `${minutes} minutes before` : 'Off'}</option>`).join('')}</select></label></div><p class="accuracy-note">Reminders appear inside the app while it is open, using the available calendar schedule. They pause when the schedule is stale. No background notification service is enabled.</p><button class="btn-secondary" type="submit">Save preferences</button><p id="watchlist-save-status" role="status"></p></form></section>
      <section class="workspace-section"><h3>New paper trade · XAU/USD</h3><p class="accuracy-note">Record a simulated decision and its outcome. Quantity is in troy ounces; prices are USD per ounce. Enter execution prices including spread/slippage, then add only costs not already reflected in those prices.</p><form id="journal-open-form"><div class="workspace-fields"><label>Direction<select id="journal-side"><option value="long">Long</option><option value="short">Short</option></select></label><label>Entry time<input id="journal-opened" type="datetime-local" step="0.001" value="${datetimeInput()}" required></label><label>Entry · USD / oz<input id="journal-entry" type="number" min="0.000001" step="any" required></label><label>Quantity · oz<input id="journal-quantity" type="number" min="0.000001" step="any" value="1" required></label><label class="workspace-wide">Decision snapshot<select id="journal-snapshot"><option value="">Manual decision · no linked analysis</option>${workspaceSnapshots.map(r => `<option value="${escape(r.id)}" ${pendingJournalSnapshot === r.id ? 'selected' : ''}>${escape(formatTimestamp(r.analyzedAt))} · ${escape(r.timeframe)} · ${escape(r.bias)}</option>`).join('')}</select></label><label class="workspace-wide">Reason for entry<textarea id="journal-notes" maxlength="2000" required placeholder="Setup, evidence, and what would invalidate it"></textarea></label></div>${analytics.error ? '<p class="accuracy-note">Saved analysis snapshots are unavailable. You can record a manual decision.</p>' : ''}<button type="submit" class="btn-secondary">Record paper entry</button><p id="journal-open-status" role="status"></p></form></section>
      <section class="workspace-section"><div class="workspace-section-heading"><h3>Paper-trading journal</h3><button id="journal-export" class="btn-secondary">Export CSV</button></div><div class="analytics-summary"><article><span>Open paper trades</span><strong>${workspaceData.summary.open}</strong></article><article><span>Closed paper trades</span><strong>${workspaceData.summary.closed}</strong></article><article><span>Recorded net result</span><strong>${number(workspaceData.summary.netPnl)} USD</strong><small>Closed manual entries only</small></article></div><div id="journal-trades"></div></section>`;
            renderJournalTrades();
            $('watchlist-form').addEventListener('submit', async (event) => {
                event.preventDefault();
                const button = event.currentTarget.querySelector('button');
                button.disabled = true;
                try {
                    workspaceData = await workspaceRequest({ action: 'preferences', indicators: [...container.querySelectorAll('input[name="watchIndicator"]:checked')].map(input => input.value), goldTimeframe: $('workspace-gold-timeframe').value, releaseAlertMinutes: Number($('workspace-release-alert').value) });
                    renderWatchlist();
                    checkReleaseReminders();
                    $('watchlist-save-status').textContent = 'Preferences saved.';
                }
                catch (error) {
                    $('watchlist-save-status').textContent = error.message;
                }
                finally {
                    button.disabled = false;
                }
            });
            $('journal-open-form').addEventListener('submit', async (event) => {
                event.preventDefault();
                const button = event.currentTarget.querySelector('button');
                button.disabled = true;
                try {
                    workspaceData = await workspaceRequest({ action: 'open', side: $('journal-side').value, openedAt: new Date($('journal-opened').value).toISOString(), entry: Number($('journal-entry').value), quantity: Number($('journal-quantity').value), snapshotId: $('journal-snapshot').value, notes: $('journal-notes').value });
                    pendingJournalSnapshot = '';
                    await renderWorkspace();
                    $('journal-open-status').textContent = 'Paper entry saved.';
                }
                catch (error) {
                    $('journal-open-status').textContent = error.message;
                }
                finally {
                    button.disabled = false;
                }
            });
            $('journal-export').addEventListener('click', exportJournal);
            renderWatchlist();
        }
        catch (error) {
            container.textContent = `Workspace unavailable: ${error.message}`;
        }
    }
    function renderJournalTrades() {
        const container = $('journal-trades');
        if (!workspaceData.trades.length) {
            container.innerHTML = '<p>No paper trades yet. Record an entry above to begin.</p>';
            return;
        }
        container.innerHTML = workspaceData.trades.map(trade => `<article class="journal-trade"><div class="workspace-section-heading"><h4>${escape(trade.side.toUpperCase())} XAU/USD · ${escape(trade.status)}</h4><strong>${trade.status === 'closed' ? `${number(trade.netPnl)} USD net` : 'Awaiting recorded exit'}</strong></div><p>Entry ${number(trade.entry)} USD / oz · ${number(trade.quantity, 4)} oz · ${escape(formatTimestamp(trade.openedAt))}</p><p>${escape(trade.notes)}</p><p class="accuracy-note">${trade.snapshot ? `Analysis ${escape(formatTimestamp(trade.snapshot.analyzedAt))} · ${escape(trade.snapshot.timeframe)} · ${escape(trade.snapshot.bias)} · candle snapshot through ${escape(trade.snapshot.asOf)}` : 'Manual decision · no linked analysis'}</p>${trade.status === 'closed' ? `<p>Exit ${number(trade.exit)} USD / oz · ${escape(formatTimestamp(trade.closedAt))}<br>Gross ${number(trade.grossPnl)} USD − extra costs ${number(trade.costs)} USD = net ${number(trade.netPnl)} USD</p><p>${escape(trade.closeNotes || '')}</p>` : `<details><summary>Record paper exit</summary><form class="journal-close-form" data-trade-id="${escape(trade.id)}"><div class="workspace-fields"><label>Exit · USD / oz<input name="exit" type="number" min="0.000001" step="any" required></label><label>Exit time<input name="closedAt" type="datetime-local" step="0.001" value="${datetimeInput()}" required></label><label>Total extra costs · USD<input name="costs" type="number" min="0" step="any" value="0" required></label><label class="workspace-wide">Exit notes<textarea name="closeNotes" maxlength="2000"></textarea></label></div><button class="btn-secondary" type="submit">Save paper exit</button><p class="journal-close-status" role="status"></p></form></details>`}</article>`).join('');
        container.querySelectorAll('.journal-close-form').forEach(form => form.addEventListener('submit', async (event) => {
            event.preventDefault();
            const button = form.querySelector('button');
            button.disabled = true;
            try {
                workspaceData = await workspaceRequest({ action: 'close', tradeId: form.dataset.tradeId, exit: Number(form.elements.exit.value), closedAt: new Date(form.elements.closedAt.value).toISOString(), costs: Number(form.elements.costs.value), closeNotes: form.elements.closeNotes.value });
                await renderWorkspace();
            }
            catch (error) {
                form.querySelector('.journal-close-status').textContent = error.message;
            }
            finally {
                button.disabled = false;
            }
        }));
    }
    function exportJournal() {
        const keys = ['id', 'symbol', 'side', 'status', 'openedAt', 'entry', 'quantity', 'closedAt', 'exit', 'costs', 'grossPnl', 'netPnl', 'notes', 'closeNotes'];
        const cell = value => {
            let text = String(value ?? '');
            if (typeof value === 'string' && /^[\s]*[=+\-@]/.test(text))
                text = "'" + text;
            return `"${text.replace(/"/g, '""')}"`;
        };
        const rows = [keys.concat('snapshotId'), ...workspaceData.trades.map(trade => keys.map(key => trade[key]).concat(trade.snapshot?.id || ''))];
        const url = URL.createObjectURL(new Blob([rows.map(row => row.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = 'quantra-paper-journal.csv';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    function calendarSurprise(actual, consensus) {
        function parse(value) {
            const m = String(value || '').trim().match(/^(\$)?([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*([KMBT%]?)$/i);
            if (!m || m[1] && m[3] === '%')
                return null;
            const suffix = m[3].toUpperCase(), scale = { K: 1e3, M: 1e6, B: 1e9, T: 1e12 }[suffix] || 1;
            const numericValue = Number(m[2].replace(/,/g, '')) * scale;
            return Number.isFinite(numericValue) ? { value: numericValue, scale, suffix, unit: m[1] ? 'USD' : suffix === '%' ? '%' : scale !== 1 ? 'scaled' : 'number' } : null;
        }
        const a = parse(actual), c = parse(consensus);
        if (!a || !c || a.unit !== c.unit)
            return '—';
        const delta = (a.value - c.value) / a.scale;
        return `${delta > 0 ? '+' : ''}${number(delta, 2)}${a.unit === '%' ? ' pp' : a.unit === 'USD' ? ` ${a.suffix} USD` : a.suffix ? ` ${a.suffix}` : ''}`;
    }
    const scoreWeights = { Growth: .25, Inflation: .35, Employment: .20, Monetary: .20 };
    const scoreRules = { ism: '(PMI − 50) ÷ 1.5', services: '(PMI − 50) ÷ 1.5', gdp: '(GDP annualized % − 2) × 2', sentiment: '(Index − 65) ÷ 4', permits: '(Permits in thousands − 1,450) ÷ 40', cpi: '(YoY % − 2) × 3', core_cpi: '(YoY % − 2) × 3', ppi: '(YoY % − 2) × 1.8', core_ppi: '(YoY % − 2) × 2.5', jobs: '(Payroll change in thousands − 110) ÷ 15', m2: '(YoY % − 4.5) × 1.6', fedfunds: '(Rate % − 2.25) × 2.2', treasury: '(Yield % − 2.5) × 2.4', fedassets: '(7.5 − Assets in trillions) × 2.5' };
    function scoreContribution(calc, item) {
        return item.score * scoreWeights[item.group] * 10 / calc.indicators.filter(i => i.group === item.group).length;
    }
    function sourceHealth(s) {
        const latest = s.points?.at(-1);
        const retrieved = Date.parse(s.retrievedAt || '');
        const age = latest ? (Date.now() - Date.parse(latest[0])) / 86400000 : Infinity;
        if (!latest)
            return { label: 'No observations', state: 'warning' };
        if (s.status === 'refresh_failed')
            return { label: 'Refresh failed · retained data', state: 'warning' };
        if (DATA.mode !== 'current')
            return { label: 'Archive', state: 'warning' };
        if (age > (s.step === 3 ? 220 : 100))
            return { label: 'Older observation', state: 'warning' };
        if (!Number.isFinite(retrieved))
            return { label: 'Retrieval time unknown', state: 'warning' };
        if (Date.now() - retrieved > 7 * 86400000)
            return { label: 'Refresh due', state: 'warning' };
        if (s.status === 'manual_snapshot')
            return { label: 'Manually verified snapshot', state: 'manual' };
        return { label: 'Recently retrieved', state: 'good' };
    }
    function sourceBadge(s) {
        const health = sourceHealth(s);
        return `<span class="source-status" data-state="${health.state}">${escape(health.label)}</span>`;
    }
    function renderSourceStatus() {
        const flagged = DATA.series.filter(s => sourceHealth(s).state === 'warning');
        const manual = DATA.series.filter(s => s.status === 'manual_snapshot');
        const macro = `Macro data · ${DATA.series.length} indicators · ${flagged.length} need attention · ${manual.length} manual snapshots · retrieved ${formatTimestamp(DATA.refreshedAt)}`;
        for (const id of ['overview-source-status', 'indicators-source-status']) {
            if ($(id)) {
                $(id).textContent = macro;
                $(id).dataset.state = flagged.length ? 'warning' : '';
            }
        }
        if ($('sidebar-status')) {
            $('sidebar-status').dataset.state = flagged.length ? 'warning' : 'good';
            $('side-status-health').textContent = flagged.length
                ? `${flagged.length} source${flagged.length === 1 ? '' : 's'} need${flagged.length === 1 ? 's' : ''} attention`
                : 'No sources need attention';
        }
        if ($('fx-source-status'))
            $('fx-source-status').textContent = 'Indicative XAUS gold feed · US macro readings follow the selected cutoff.';
        if ($('calendar-source-status')) {
            const actualsState = { current: 'checked · delayed updates', stale: 'cached / stale', unavailable: 'unavailable' }[calendarData?.actualsStatus] || calendarData?.actualsStatus || 'limited coverage';
            const actuals = `${calendarData?.actualsSource || 'Released values'}: ${actualsState}`;
            const actualsTime = calendarData?.actualsFetchedAt ? ` · values checked ${formatTimestamp(calendarData.actualsFetchedAt)}` : '';
            const warning = [calendarData?.actualsWarning, calendarData?.warning, calendarRefreshError].filter(Boolean).join(' · ');
            $('calendar-source-status').textContent = calendarData?.error
                ? `Calendar unavailable · ${calendarData.error}`
                : calendarData
                    ? `${calendarData.source || 'Calendar provider'} · schedule ${calendarData.stale ? 'cached / stale' : 'retrieved'} ${formatTimestamp(calendarData.fetchedAt)} · ${actuals}${actualsTime}${warning ? ` · ${warning}` : ''} · times shown in your local timezone`
                    : 'Calendar · waiting for provider';
            $('calendar-source-status').dataset.state = calendarData?.error ? 'error' : (calendarData?.stale || warning) ? 'warning' : '';
        }
        if ($('source-health-content'))
            $('source-health-content').innerHTML = `<p class="accuracy-note">Reference periods identify observations, not publication dates. Retrieval times show when the app downloaded or verified data. Historical views use revised observations, not historical release vintages.</p><div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Indicator</th><th>Status</th><th>Latest reference period</th><th>Retrieved / verified</th><th>Source</th></tr></thead><tbody>${DATA.series.map(s => `<tr><td>${escape(s.name)}</td><td>${sourceBadge(s)}</td><td>${escape(s.points?.at(-1)?.[0] || '—')}</td><td>${escape(formatTimestamp(s.retrievedAt))}</td><td>${/^https:\/\//.test(s.url || '') ? `<a href="${escape(s.url)}" target="_blank" rel="noopener noreferrer">${escape(s.provider || 'Source')} · ${escape(s.seriesId || s.id)}</a>` : escape(s.provider || DATA.source)}</td></tr>`).join('')}</tbody></table></div>`;
    }
    function renderDailyBriefing() {
        const container = $('daily-briefing-content');
        if (!container)
            return;
        const calc = computeMacroCalculations();
        const now = Date.now();
        const events = (calendarData?.events || []).filter(e => e.timeKnown && Date.parse(e.date) > now && Date.parse(e.date) <= now + 7 * 86400000).sort((a, b) => Date.parse(a.date) - Date.parse(b.date));
        const high = events.filter(e => /high/i.test(e.impact || ''));
        const upcoming = (high.length ? high : events).slice(0, 3);
        const contributors = calc.indicators.map(i => ({ ...i, contribution: scoreContribution(calc, i) })).sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution)).slice(0, 3);
        const health = DATA.series.filter(s => sourceHealth(s).state === 'warning');
        const gold = terminalInsights.gold;
        const technical = terminalInsights.technical;
        const goldAge = gold ? Date.now() - Date.parse(gold.fetchedAt) : Infinity;
        const goldCurrent = gold && !gold.stale && goldAge >= 0 && goldAge < 2 * 60000;
        const techCurrent = technical && goldCurrent && technical.timeframe === gold.timeframe && technical.asOf === gold.closedCandles?.at(-1)?.time;
        const conflicts = [];
        if (calendarData?.stale)
            conflicts.push('The calendar schedule is cached after a failed refresh; release times may have changed.');
        if (calc.growthAvg * calc.inflAvg < 0)
            conflicts.push('Growth and inflation scores point in opposite directions.');
        if (technical?.higherTimeframes?.some(c => !c.unavailable && c.bias !== 'neutral' && technical.bias !== 'neutral' && c.bias !== technical.bias))
            conflicts.push('Gold analysis conflicts with at least one higher-timeframe structure.');
        if (technical?.higherTimeframes?.some(c => c.unavailable))
            conflicts.push('Some higher-timeframe gold context was unavailable during analysis.');
        if (health.length)
            conflicts.push(`${health.length} macro inputs need attention; inspect Data sources before interpreting the score.`);
        container.innerHTML = `<div class="briefing-context">${escape(new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'Asia/Phnom_Penh' }).format(new Date()))} · Macro cutoff ${escape(state.cutoff)}${state.simActive ? ' · SIMULATED growth / inflation' : ''} · Calculated from available data</div><div class="briefing-grid">
      <article><h3>Macro direction</h3><p><strong>${escape(calc.regimeName)}</strong></p><p>${calc.indicators.length ? `${escape(calc.stance)} · USD score ${number(calc.netScore, 1)} / 100` : 'Insufficient macro observations at this cutoff.'}</p><p class="accuracy-note">${calc.indicators.length} scored inputs at this cutoff. Rule-based score; directional market performance has not been measured.</p></article>
      <article><h3>What changed</h3>${contributors.map(i => { const s = DATA.series.find(s => s.id === i.id); const r = s && summary(s); return `<p><strong>${escape(i.name)}</strong> · ${number(i.contribution, 1)} score points${r?.last ? `<br><span class="accuracy-note">${escape(dateLabel(r.last[0]))} · ${r.delta === null || r.delta === undefined ? 'No prior comparison' : escape(deltaLabel(s, r.delta))}</span>` : ''}</p>`; }).join('') || '<p>No indicator contributions available.</p>'}</article>
      <article><h3>Upcoming releases · 7 days</h3>${upcoming.map(e => `<p><strong>${escape(e.title)}</strong><br>${escape(formatTimestamp(e.date))} · ${escape(e.impact || 'Impact unspecified')}<br><span class="accuracy-note">Consensus ${escape(e.consensus || 'Unavailable')}</span></p>`).join('') || `<p>${calendarData?.error ? 'Calendar unavailable.' : calendarData ? 'No scheduled releases in the available feed for this window.' : 'Loading calendar…'}</p>`}</article>
      <article><h3>Gold context</h3><p>${gold ? `${escape(gold.timeframe)} gold feed · ${goldCurrent ? 'recently received' : 'stale / unavailable'}` : 'Gold feed connecting…'}</p><p>${technical ? `${escape(technical.bias.toUpperCase())} gold analysis · ${escape(technical.timeframe)} · ${techCurrent ? 'matches latest closed candle' : 'earlier candle snapshot'}<br><span class="accuracy-note">Analyzed ${escape(formatTimestamp(technical.analyzedAt))}</span>` : 'Gold analysis starts when you click Analyze & mark POI.'}</p><p class="accuracy-note">XAU/USD relative value shows observed US macro drivers. Macro readings and chart analysis can cover different periods.</p></article>
      </div>${conflicts.length ? `<div class="briefing-alert"><strong>Signals to reconcile</strong><p>${conflicts.map(escape).join('<br>')}</p></div>` : `<p class="briefing-note accuracy-note">No explicit disagreement detected among the available rule-based signals. This does not establish predictive confidence.</p>`}`;
        const actions = $('briefing-actions');
        if (actions) {
            actions.innerHTML = '<button class="btn-secondary" data-open-view="calendar">View calendar</button><button class="btn-secondary" data-open-view="technical">Open gold chart</button><button class="btn-secondary" data-open-view="accuracy">Review accuracy</button>';
            actions.querySelectorAll('[data-open-view]').forEach(button => button.addEventListener('click', () => switchView(button.dataset.openView)));
        }
        renderSourceStatus();
        renderWatchlist();
        checkReleaseReminders();
    }
    async function renderAnalytics() {
        const container = $('analytics-content');
        if (!container)
            return;
        try {
            const result = window.electronAPI ? await window.electronAPI.getAnalytics() : await (await fetch('/api/analytics')).json();
            if (result.error)
                throw new Error(result.error);
            const metric = value => value === null || value === undefined ? '—' : number(value, 3);
            const c = result.calendar, m = result.indicators, t = result.technical;
            const g = result.goldBias || { scored: 0, pending: 0, hitRate: null, events: [] };
            const hitRate = g.hitRate === null || g.hitRate === undefined ? '—' : `${number(g.hitRate * 100, 0)}%`;
            container.innerHTML = `<div class="analytics-summary"><article><span>Calendar forecasts</span><strong>${c.scored} scored</strong><small>${c.pending} pending · compared with consensus</small></article><article><span>Indicator forecasts</span><strong>${m.scored} scored</strong><small>${m.pending} pending · compared with persistence</small></article><article><span>Gold monthly bias</span><strong>${hitRate} hit rate</strong><small>${g.scored} scored · ${g.pending} pending</small></article><article><span>Technical analysis</span><strong>${t.total} snapshots</strong><small>Zone interactions tracked; no trade win rate</small></article></div>
      <section class="analytics-section"><h3>Economic calendar</h3><p class="accuracy-note">First eligible pre-release prediction and first recorded actual are frozen. Actuals may be provider or user recorded; first-release vintage is not guaranteed. Comparisons use matched releases.</p>${c.groups.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release</th><th>Scored</th><th>AI MAE</th><th>Bias</th><th>Paired AI / consensus MAE</th></tr></thead><tbody>${c.groups.map(g => `<tr><td>${escape(g.title)}</td><td>${g.count}</td><td>${metric(g.mae)} ${escape(g.unit)}</td><td>${metric(g.bias)} ${escape(g.unit)}</td><td>${metric(g.pairedModelMae)} / ${metric(g.consensusMae)} · ${g.consensusCount} matched</td></tr>`).join('')}</tbody></table></div>` : '<p>No scored calendar forecasts yet. Analyze an upcoming numeric release before its scheduled time to begin tracking.</p>'}<button id="analytics-open-calendar" class="btn-secondary">Calendar outcomes & source entries</button></section>
      <section class="analytics-section"><h3>Indicator forecasts</h3><p class="accuracy-note">Tracking begins with newly generated forecasts. The first estimate per indicator and target is frozen. Actuals are frozen on first observation by this tracker from downloaded data, which may already include revisions. Legacy forecasts are not retroactively scored. MAE and bias use each indicator’s displayed units; values across units are not pooled. Derived payroll levels are marked and are not independent forecasts.</p>${m.groups.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Indicator</th><th>Unit</th><th>Scored / pending</th><th>AI MAE</th><th>Persistence MAE</th><th>Bias</th></tr></thead><tbody>${m.groups.map(g => `<tr><td>${escape(g.name)}${g.derived ? ' · derived' : ''}</td><td>${escape(g.unit)}</td><td>${g.scored} / ${g.pending}</td><td>${metric(g.mae)}</td><td>${metric(g.baselineMae)}</td><td>${metric(g.bias)}</td></tr>`).join('')}</tbody></table></div>` : '<p>No tracked indicator forecasts yet. Generate forecasts in Indicators to begin.</p>'}${m.events.length ? `<details><summary>Saved estimates and outcomes · latest 100</summary><div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Indicator / target</th><th>Frozen at</th><th>Estimate / baseline</th><th>First observed actual</th></tr></thead><tbody>${m.events.map(r => `<tr><td>${escape(r.name)}<br>${escape(r.targetDate)}</td><td>${escape(formatTimestamp(r.predictedAt))}</td><td>${metric(r.estimate)} / ${metric(r.baseline)} ${escape(r.unit)}</td><td>${r.actual === null ? 'Pending' : `${metric(r.actual)} ${escape(r.unit)}<br>${escape(formatTimestamp(r.actualRecordedAt))}`}</td></tr>`).join('')}</tbody></table></div></details>` : ''}</section>
      <section class="analytics-section"><h3>Gold monthly bias</h3><p class="accuracy-note">First bias freeze for each calendar month is kept. After the month ends, daily gold closes classify the outcome as bullish (≥ +1%), bearish (≤ −1%), or choppy. Hit rate is directional agreement only — not a trade P&amp;L.</p>${g.events.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Month</th><th>Frozen bias</th><th>Score</th><th>Gold return</th><th>Actual / hit</th></tr></thead><tbody>${g.events.map(r => `<tr><td>${escape(monthName(r.month))}</td><td>${escape(r.label || r.bias)}</td><td>${r.net >= 0 ? '+' : ''}${number(r.net, 1)}</td><td>${r.actualReturn === null || r.actualReturn === undefined ? 'Pending' : `${r.actualReturn >= 0 ? '+' : ''}${number(r.actualReturn, 2)}%`}</td><td>${r.actualBias ? `${escape(r.actualBias)}${r.hit ? ' · hit' : ' · miss'}` : 'Pending'}</td></tr>`).join('')}</tbody></table></div>` : '<p>No frozen monthly gold biases yet. Open XAU/USD relative value to freeze this month’s bias.</p>'}</section>
      <section class="analytics-section"><h3>Technical zone outcomes</h3><p class="accuracy-note">Snapshots are saved only when you request analysis. The connected feed evaluates later closed candles that began after the analysis completed. A touch means price overlapped the zone; invalidation means a close beyond its boundary. These are descriptive outcomes, not profitable trades. Missing candle coverage is flagged. Earlier analyses are not imported.</p>${t.events.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Analyzed / timeframe</th><th>Bias</th><th>Zones</th><th>Later bars / coverage</th></tr></thead><tbody>${t.events.map(r => `<tr><td>${escape(formatTimestamp(r.analyzedAt))}<br>${escape(r.timeframe)}</td><td>${escape(r.bias)}</td><td>${r.zones.length ? r.zones.map(z => `${escape(z.label)}: ${escape(z.outcome)}${z.firstTouch ? ` · touched ${escape(formatTimestamp(z.firstTouch))}` : ''}${z.invalidatedAt ? ` · invalidated ${escape(formatTimestamp(z.invalidatedAt))}` : ''}`).join('<br>') : 'No zones identified'}</td><td>${r.evaluatedBars} · ${escape(r.coverage)}</td></tr>`).join('')}</tbody></table></div>` : '<p>No saved technical snapshots yet. Click Analyze & mark POI on the gold chart to begin.</p>'}</section>
      <section class="analytics-section"><h3>Coverage & interpretation</h3><p>Macro regime, USD scorecard and tactical playbooks still have no validated outcome score. Gold monthly bias now tracks directional hit rate after each month closes.</p><p class="accuracy-note">Small samples do not establish predictive skill. Calendar, indicator, gold-bias and zone metrics measure different things and are not pooled into one accuracy percentage.</p></section>`;
            $('analytics-open-calendar').addEventListener('click', () => { switchView('calendar'); $('calendar-accuracy-panel').open = true; $('calendar-accuracy-panel').scrollIntoView({ behavior: 'smooth' }); });
        }
        catch (err) {
            container.textContent = `Accuracy dashboard unavailable: ${err.message}`;
        }
    }
    function renderCockpit() {
        const calc = computeMacroCalculations();
        // 1. Update KPI Strip
        $('kpi-score-val').textContent = (calc.netScore >= 0 ? '+' : '') + calc.netScore.toFixed(1);
        $('kpi-score-pill').textContent = calc.stance.split('/')[0].trim();
        $('kpi-score-pill').className = `kpi-pill ${calc.stancePill}`;
        $('kpi-score-desc').textContent = calc.stanceDesc;
        $('kpi-score-card').className = `kpi-card ${calc.cardClass}`;
        const meterHalf = Math.min(50, Math.abs(calc.netScore) / 2);
        $('kpi-score-meter').style.width = `${meterHalf}%`;
        $('kpi-score-meter').style.left = `${calc.netScore >= 0 ? 50 : 50 - meterHalf}%`;
        $('kpi-score-meter').style.background = calc.netScore >= 0 ? 'var(--bullish)' : 'var(--bearish)';
        $('kpi-regime-val').textContent = calc.regimeName.split(':')[1]?.trim() || calc.regimeName;
        $('kpi-regime-pill').textContent = calc.regimeName.split(':')[0]?.trim() || 'REGIME';
        $('kpi-regime-pill').className = `kpi-pill ${calc.regimePill}`;
        $('kpi-regime-desc').textContent = calc.regimeDesc;
        // FX and rates cards mirror the playbook for the same regime as the Regime card (including a what-if simulation).
        const regimeTag = (calc.regimeName.split(':')[0] || 'Regime').trim();
        const regimePlaybook = playbookFor(calc.regimeId);
        [['fx', 'Foreign Exchange'], ['rates', 'Fixed Income']].forEach(([key, assetName]) => {
            const entry = regimePlaybook.find(card => card.asset.includes(assetName));
            if (!entry)
                return;
            $(`kpi-${key}-val`).textContent = biasLabel(entry.bias);
            $(`kpi-${key}-pill`).textContent = `${regimeTag} playbook`;
            $(`kpi-${key}-pill`).className = `kpi-pill ${entry.bClass}`;
            $(`kpi-${key}-desc`).textContent = entry.text;
            $(`kpi-${key}-desc`).title = entry.text;
        });
        $('scorecard-total-badge').textContent = `Net: ${(calc.netScore >= 0 ? '+' : '') + calc.netScore.toFixed(1)} / 100`;
        $('regime-coord-badge').textContent = `Growth ${calc.growthAvg >= 0 ? '+' : ''}${calc.growthAvg.toFixed(1)} · Infl ${calc.inflAvg >= 0 ? '+' : ''}${calc.inflAvg.toFixed(1)}`;
        $('cockpit-regime-title').textContent = calc.regimeName;
        $('cockpit-regime-title').className = `regime-badge ${calc.regimePill}`;
        $('cockpit-regime-text').textContent = calc.regimeDesc;
        // 2. Render Scorecard Table
        $('scorecard-method').textContent = `Group weights: Growth 25% · Inflation 35% · Employment 20% · Monetary 20%. Each group averages its available indicator scores (clamped to −10…+10), then contributes weight × average × 10 to the USD total. ${state.simActive ? 'Growth and inflation are simulated; their observed row contributions do not reproduce the simulated total.' : 'Row contributions add up to the observed USD total before rounding.'} Thresholds are heuristic assumptions, not calibrated probabilities.`;
        renderScorecardTable(calc);
        // 3. Render Quadrant Matrix Chart
        renderQuadrantChart(calc.growthAvg, calc.inflAvg);
        // 4. Render Playbooks
        renderPlaybooks(state.playbookRegime === 'actual' ? calc.regimeId : state.playbookRegime);
        renderDailyBriefing();
    }
    function renderScorecardTable(calc) {
        const groupOrder = ['Growth', 'Inflation', 'Employment', 'Monetary'];
        let html = '';
        const q = state.scorecardSearch.trim().toLowerCase();
        groupOrder.forEach(grp => {
            if (state.scorecardGroup !== 'all' && state.scorecardGroup !== grp)
                return;
            let items = calc.indicators.filter(x => x.group === grp);
            if (q) {
                items = items.filter(x => x.name.toLowerCase().includes(q) || x.comment.toLowerCase().includes(q) || x.state.toLowerCase().includes(q));
            }
            if (!items.length)
                return;
            const grpAvg = grp === 'Growth' ? calc.growthAvg : grp === 'Inflation' ? calc.inflAvg : grp === 'Employment' ? calc.empAvg : calc.monAvg;
            html += `<tr class="scorecard-group-row">
        <td colspan="2">${grp.toUpperCase()} MOMENTUM</td>
        <td colspan="2" style="text-align: right; color: ${grpAvg >= 0 ? 'var(--bullish)' : 'var(--bearish)'};">
          Score: ${(grpAvg >= 0 ? '+' : '') + grpAvg.toFixed(1)} / 10.0
        </td>
      </tr>`;
            items.forEach(item => {
                const source = DATA.series.find(s => s.id === item.id);
                const readings = source && summary(source);
                const contribution = scoreContribution(calc, item);
                const health = source ? sourceHealth(source) : null;
                const color = item.score > 0.5 ? 'var(--bullish)' : item.score < -0.5 ? 'var(--bearish)' : 'var(--neutral)';
                const valStr = number(item.val, item.unit.startsWith('%') ? 2 : 1);
                const widthPct = Math.min(50, Math.abs(item.score) * 5);
                const leftPct = item.score >= 0 ? 50 : 50 - widthPct;
                const asOf = readings?.last ? dateLabel(readings.last[0]) : 'No reading';
                const change = readings?.delta === null || readings?.delta === undefined ? '—' : deltaLabel(source, readings.delta);
                html += `<tr class="scorecard-row-interactive" data-id="${item.id}" title="Click to view full history chart in Observatory">
          <td class="sc-name">
            <button type="button" class="sc-toggle" title="Show calculation" aria-expanded="false" aria-controls="sc-detail-${item.id}" aria-label="Show calculation for ${escape(item.name)}"><span aria-hidden="true">▸</span></button>
            <strong>${escape(item.name)}</strong>${health?.state === 'warning' ? `<span class="sc-flag" role="img" aria-label="${escape(health.label)}" title="${escape(health.label)}"></span>` : ''}
          </td>
          <td class="sc-num">${escape(valStr)}&nbsp;<span class="sc-unit">${escape(item.unit)}</span><span class="sc-sub">${escape(asOf)} · ${escape(change)}</span></td>
          <td>
            <div class="score-bar-wrap">
              <span class="score-pill" style="color: ${color};">${item.score >= 0 ? '+' : ''}${item.score.toFixed(1)}</span>
              <div class="score-bar-track">
                <div class="score-bar-fill" style="left: ${leftPct}%; width: ${widthPct}%; background: ${color};"></div>
              </div>
            </div>
          </td>
          <td><span class="badge-pill">${escape(item.state)}</span></td>
        </tr>
        <tr class="scorecard-detail-row" id="sc-detail-${item.id}" hidden>
          <td colspan="4">
            <dl class="sc-detail">
              <div><dt>Formula</dt><dd>${escape(scoreRules[item.id] || '—')} · clamped −10…+10</dd></div>
              <div><dt>USD contribution</dt><dd>${contribution >= 0 ? '+' : ''}${number(contribution, 2)} USD points · ${number(scoreWeights[item.group] * 100, 0)}% group weight</dd></div>
              <div><dt>Insight</dt><dd>${escape(item.comment)}</dd></div>
              <div><dt>Source</dt><dd>${source ? sourceBadge(source) : '—'}</dd></div>
            </dl>
          </td>
        </tr>`;
            });
        });
        if (!html) {
            html = '<tr><td colspan="4" style="text-align: center; color: var(--text-muted); padding: 24px;">No matching drivers found.</td></tr>';
        }
        $('scorecard-rows').innerHTML = html;
        // Click row -> switch to Observatory & select indicator
        document.querySelectorAll('.scorecard-row-interactive').forEach(row => {
            row.addEventListener('click', () => {
                state.selected = row.dataset.id;
                switchView('observatory');
            });
        });
        // The ▸ toggle expands the calculation under its row without opening the indicator.
        document.querySelectorAll('.sc-toggle').forEach(toggle => {
            toggle.addEventListener('click', event => {
                event.stopPropagation();
                const open = toggle.getAttribute('aria-expanded') !== 'true';
                toggle.setAttribute('aria-expanded', String(open));
                $(toggle.getAttribute('aria-controls')).hidden = !open;
            });
        });
    }
    // -------------------------------------------------------------------------
    // MACRO REGIME 4-QUADRANT SVG CHART
    // -------------------------------------------------------------------------
    function renderQuadrantChart(gx, iy) {
        const root = $('quadrant-chart');
        if (!root)
            return;
        if (gx === undefined || iy === undefined) {
            const calc = computeMacroCalculations();
            gx = calc.growthAvg;
            iy = calc.inflAvg;
        }
        const w = root.clientWidth || 400;
        const h = 330;
        const pad = 42;
        const midX = w / 2;
        const midY = h / 2;
        const toX = val => midX + (clamp(val, -10, 10) / 10) * (midX - pad);
        const toY = val => midY - (clamp(val, -10, 10) / 10) * (midY - pad);
        const ptX = toX(gx);
        const ptY = toY(iy);
        // Trailing 3-month vector trail
        const prevGx = clamp(gx - 0.9, -9, 9);
        const prevIy = clamp(iy - 1.4, -9, 9);
        const prevX = toX(prevGx);
        const prevY = toY(prevIy);
        root.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" style="display:block;">
        <defs>
          <radialGradient id="ptGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#00d2ff" stop-opacity="0.9"/>
            <stop offset="100%" stop-color="#00d2ff" stop-opacity="0"/>
          </radialGradient>
          <marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="#00d2ff" />
          </marker>
        </defs>

        <!-- Quadrant Background Zones -->
        <!-- Q2: Stagflation (Top Left) -->
        <rect x="${pad}" y="${pad}" width="${midX - pad}" height="${midY - pad}" fill="rgba(244, 63, 94, 0.08)" rx="4" />
        <text x="${pad + 12}" y="${pad + 20}" fill="var(--bearish)" font-size="11" font-weight="800">Q2: STAGFLATION</text>
        <text x="${pad + 12}" y="${pad + 34}" fill="var(--text-muted)" font-size="9.5">Growth decelerating · Inflation sticky</text>

        <!-- Q1: Reflation (Top Right) -->
        <rect x="${midX}" y="${pad}" width="${midX - pad}" height="${midY - pad}" fill="rgba(16, 185, 129, 0.08)" rx="4" />
        <text x="${w - pad - 12}" y="${pad + 20}" text-anchor="end" fill="var(--bullish)" font-size="11" font-weight="800">Q1: REFLATION</text>
        <text x="${w - pad - 12}" y="${pad + 34}" text-anchor="end" fill="var(--text-muted)" font-size="9.5">Growth expanding · Pricing power</text>

        <!-- Q3: Deflation (Bottom Left) -->
        <rect x="${pad}" y="${midY}" width="${midX - pad}" height="${midY - pad}" fill="rgba(168, 85, 247, 0.08)" rx="4" />
        <text x="${pad + 12}" y="${h - pad - 22}" fill="var(--accent-purple)" font-size="11" font-weight="800">Q3: DEFLATION</text>
        <text x="${pad + 12}" y="${h - pad - 10}" fill="var(--text-muted)" font-size="9.5">Contraction · Aggressive easing</text>

        <!-- Q4: Goldilocks (Bottom Right) -->
        <rect x="${midX}" y="${midY}" width="${midX - pad}" height="${midY - pad}" fill="rgba(0, 210, 255, 0.08)" rx="4" />
        <text x="${w - pad - 12}" y="${h - pad - 22}" text-anchor="end" fill="var(--accent-cyan)" font-size="11" font-weight="800">Q4: GOLDILOCKS</text>
        <text x="${w - pad - 12}" y="${h - pad - 10}" text-anchor="end" fill="var(--text-muted)" font-size="9.5">Growth robust · Inflation easing</text>

        <!-- Center Crosshair Axes -->
        <line x1="${pad}" y1="${midY}" x2="${w - pad}" y2="${midY}" stroke="var(--chart-crosshair)" stroke-width="1.5" stroke-dasharray="3 3"/>
        <line x1="${midX}" y1="${pad}" x2="${midX}" y2="${h - pad}" stroke="var(--chart-crosshair)" stroke-width="1.5" stroke-dasharray="3 3"/>

        <!-- Axis Labels -->
        <text x="${w - pad}" y="${midY - 8}" text-anchor="end" fill="var(--text-secondary)" font-size="10" font-weight="700">Growth (+)</text>
        <text x="${pad}" y="${midY - 8}" text-anchor="start" fill="var(--text-secondary)" font-size="10" font-weight="700">Growth (-)</text>
        <text x="${midX + 8}" y="${pad + 14}" fill="var(--text-secondary)" font-size="10" font-weight="700">Inflation (+)</text>
        <text x="${midX + 8}" y="${h - pad - 6}" fill="var(--text-secondary)" font-size="10" font-weight="700">Inflation (-)</text>

        <!-- Trailing Vector (3M ago -> Now) -->
        <line x1="${prevX}" y1="${prevY}" x2="${ptX}" y2="${ptY}" stroke="#00d2ff" stroke-width="2.5" stroke-dasharray="4 3" marker-end="url(#arrow)" opacity="0.8"/>
        <circle cx="${prevX}" cy="${prevY}" r="4" fill="#64748b"/>
        <text x="${prevX}" y="${prevY - 8}" text-anchor="middle" fill="#94a3b8" font-size="9" font-family="var(--font-mono)">3M Ago</text>

        <!-- Current Coordinate Point with Pulse Glow -->
        <circle cx="${ptX}" cy="${ptY}" r="18" fill="url(#ptGlow)"/>
        <circle cx="${ptX}" cy="${ptY}" r="6.5" fill="#00d2ff" stroke="#ffffff" stroke-width="2"/>
        <text x="${ptX}" y="${ptY - 12}" text-anchor="middle" fill="var(--text-highlight)" font-size="11" font-weight="800" font-family="var(--font-mono)">${state.simActive ? 'SIM' : 'NOW'}</text>
      </svg>
    `;
    }
    // Tactical Asset Class Playbooks
    const PLAYBOOKS = {
        reflation: [
            { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--bullish);"></i> Foreign Exchange (FX)', bias: 'BEARISH USD / LONG CARRY', bClass: 'bg-bullish', text: 'Pro-cyclical high-beta FX outperformance: Long AUD, CAD, and NZD against funding currencies (JPY, CHF). USD softens as global growth outside the US accelerates.' },
            { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--bearish);"></i> Fixed Income & Yield Curve', bias: 'BEAR STEEPENER', bClass: 'bg-bearish', text: 'Underweight duration across 10Y/30Y Treasuries. Yields rise aggressively driven by rising real growth expectations and breakeven inflation.' },
            { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--bullish);"></i> Equities & Sectors', bias: 'OVERWEIGHT VALUE & CYCLICALS', bClass: 'bg-bullish', text: 'Financials, Industrials, Materials, and Energy lead market alpha. Small-caps (Russell 2000) outperform megacap tech on accelerating economic demand.' },
            { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--bullish);"></i> Commodities', bias: 'STRONGLY BULLISH', bClass: 'bg-bullish', text: 'Industrial metals (Copper, Iron Ore) and Crude Oil surge on global supply-demand tightness. Broad commodity index long is prime trade.' }
        ],
        stagflation: [
            { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--bullish);"></i> Foreign Exchange (FX)', bias: 'BULLISH USD / SHORT CARRY', bClass: 'bg-bullish', text: 'Long USD on yield preservation and international cash liquidity. Short low-yielding G10 currencies (JPY, EUR, CHF) squeezed by higher global commodity import bills.' },
            { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--bearish);"></i> Fixed Income & Yield Curve', bias: 'BEAR FLATTENER / SHORT BONDS', bClass: 'bg-bearish', text: '2Y yields press higher as central banks maintain restrictive terminal rates. Term premium rises; hold short-duration T-Bills and floating rates.' },
            { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--neutral);"></i> Equities & Sectors', bias: 'DEFENSIVE / QUALITY POSTURE', bClass: 'bg-neutral', text: 'Underweight high-PE growth tech vulnerable to discount rate surges. Overweight Healthcare, Consumer Staples, and cash-rich dividend aristocrats.' },
            { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--bullish);"></i> Commodities', bias: 'BULLISH ENERGY & GOLD', bClass: 'bg-bullish', text: 'Crude oil and natural gas benefit from structural supply constraints. Gold outperforms as a premier hedge against currency debasement and real stagflation.' }
        ],
        deflation: [
            { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--neutral);"></i> Foreign Exchange (FX)', bias: 'LONG SAFE HAVENS', bClass: 'bg-neutral', text: 'Buy defensive safe havens: Long JPY (unwinding of global carry trades), Long CHF, and USD cash. Avoid commodity currencies (AUD, CAD, NZD).' },
            { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--bullish);"></i> Fixed Income & Yield Curve', bias: 'BULL STEEPENER / BUY 10Y/30Y', bClass: 'bg-bullish', text: 'Maximum long duration exposure. Benchmark 10Y and 30Y Treasury yields plummet as the market prices rapid emergency policy rate cuts.' },
            { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--bearish);"></i> Equities & Sectors', bias: 'UNDERWEIGHT EQUITIES', bClass: 'bg-bearish', text: 'Severe earnings contraction and multiple compression. Rotate capital strictly into defensive utilities or cash equivalents.' },
            { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--bearish);"></i> Commodities', bias: 'STRONGLY BEARISH COMMODITIES', bClass: 'bg-bearish', text: 'Sell Copper, WTI Crude, and Industrial Metals. Disinflationary demand collapse cripples physical commodity consumption.' }
        ],
        goldilocks: [
            { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--accent-cyan);"></i> Foreign Exchange (FX)', bias: 'SOFT USD / RISK-ON FX', bClass: 'bg-cyan', text: 'Strong global risk sentiment favors high-yielding carry trades and growth currencies (AUD/USD, EUR/USD). Modest USD weakness.' },
            { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--accent-cyan);"></i> Fixed Income & Yield Curve', bias: 'BULL FLATTENER / STABLE YIELDS', bClass: 'bg-cyan', text: 'Yields stabilize as inflation normalizes. Attractive carry in investment-grade corporate credit and municipal bonds.' },
            { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--bullish);"></i> Equities & Sectors', bias: 'STRONGLY BULLISH TECH & GROWTH', bClass: 'bg-bullish', text: 'Prime sweet-spot for equities: Nasdaq 100, S&P 500, semiconductor leaders, and growth stocks expand multiples in an ideal non-inflationary boom.' },
            { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--neutral);"></i> Commodities', bias: 'SELECTIVE / RANGE-BOUND', bClass: 'bg-neutral', text: 'Industrial metals post moderate gains; Gold and energy remain range-bound without urgent inflation or panic hedging demand.' }
        ]
    };
    // "BEARISH USD / LONG CARRY" -> "Bearish USD / long carry"
    const BIAS_ACRONYMS = new Set(['USD', 'FX', '10Y/30Y']);
    function biasLabel(bias) {
        const words = String(bias).split(' ').map(word => BIAS_ACRONYMS.has(word) ? word : word.toLowerCase());
        if (words[0] && !BIAS_ACRONYMS.has(words[0]))
            words[0] = words[0].charAt(0).toUpperCase() + words[0].slice(1);
        return words.join(' ');
    }
    function playbookFor(regimeId) {
        return PLAYBOOKS[regimeId] || PLAYBOOKS.reflation;
    }
    function renderPlaybooks(regimeId) {
        const cards = playbookFor(regimeId);
        $('playbook-cards').innerHTML = cards.map(c => `
      <div class="playbook-card">
        <div class="playbook-card-header">
          <div class="playbook-asset">${c.asset}</div>
          <span class="playbook-bias ${c.bClass}">${escape(c.bias)}</span>
        </div>
        <div class="playbook-text">${escape(c.text)}</div>
      </div>
    `).join('');
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons({ root: $('playbook-cards') });
            }
            catch (e) { }
        }
    }
    // -------------------------------------------------------------------------
    // VIEW 2: XAU/USD RELATIVE VALUE
    // -------------------------------------------------------------------------
    // Real yields + USD first; levels blended with month-over-month changes.
    const GOLD_BIAS_DRIVERS = ['tips', 'usd', 'fedfunds', 'treasury', 'cpi', 'core_cpi', 'm2'];
    function scoreGoldDrivers(readings, changes = {}) {
        const hasTips = readings.tips !== null && readings.tips !== undefined;
        const hasUsd = readings.usd !== null && readings.usd !== undefined;
        const specs = [
            { id: 'tips', name: '10Y TIPS real yield', weight: 0.32, level: v => clamp((1.0 - v) * 3.0), change: d => clamp(-d * 8.0) },
            { id: 'usd', name: 'Broad USD index', weight: 0.28, level: v => clamp((120.0 - v) / 4.0), change: d => clamp(-d * 1.8) },
            { id: 'fedfunds', name: 'Fed Funds', weight: 0.12, level: v => clamp((2.25 - v) * 2.2), change: d => clamp(-d * 6.0) },
            { id: 'm2', name: 'M2 growth', weight: 0.12, level: v => clamp((v - 4.5) * 1.6), change: d => clamp(d * 2.0) },
            { id: 'treasury', name: '10-year Treasury', weight: hasTips ? 0.08 : 0.16, level: v => clamp((2.5 - v) * 2.4), change: d => clamp(-d * 5.0) },
            { id: 'cpi', name: 'CPI', weight: (hasTips || hasUsd) ? 0.04 : 0.12, level: v => clamp((v - 2.0) * 1.5), change: d => clamp(d * 3.0) },
            { id: 'core_cpi', name: 'Core CPI', weight: (hasTips || hasUsd) ? 0.04 : 0.12, level: v => clamp((v - 2.0) * 1.5), change: d => clamp(d * 3.0) }
        ];
        const items = specs.filter(s => readings[s.id] !== null && readings[s.id] !== undefined).map(s => {
            const level = s.level(readings[s.id]);
            const delta = changes[s.id];
            const score = delta === null || delta === undefined ? level : (0.45 * level + 0.55 * s.change(delta));
            return { id: s.id, name: s.name, value: readings[s.id], change: delta ?? null, score, weight: s.weight };
        });
        if (!items.length)
            return { items: [], net: null };
        const weightSum = items.reduce((sum, item) => sum + item.weight, 0);
        const net = items.reduce((sum, item) => sum + item.score * (item.weight / weightSum), 0);
        return { items, net: Math.round(net * 10) / 10 };
    }
    function classifyGoldBias(net) {
        if (net === null)
            return { bias: 'unavailable', label: 'UNAVAILABLE', pill: 'bg-neutral', desc: 'Need real yields, USD, rates, inflation, or liquidity readings at this cutoff.' };
        if (net >= 1.5)
            return { bias: 'bullish', label: 'BULLISH', pill: 'bg-bullish', desc: 'Falling real yields / softer dollar and supportive liquidity favor gold vs USD this month.' };
        if (net <= -1.5)
            return { bias: 'bearish', label: 'BEARISH', pill: 'bg-bearish', desc: 'Rising real yields / firmer dollar or tighter conditions weigh on gold vs USD this month.' };
        return { bias: 'choppy', label: 'CHOPPY', pill: 'bg-neutral', desc: 'Gold drivers are mixed; expect range-bound / two-way conditions rather than a clean trend.' };
    }
    function goldBiasReason(items) {
        if (!items.length)
            return 'No scored drivers available.';
        const ranked = [...items].sort((a, b) => Math.abs(b.score) - Math.abs(a.score)).slice(0, 2);
        return ranked.map(item => {
            const tilt = item.score > 0.5 ? 'supports gold' : item.score < -0.5 ? 'pressures gold' : 'is near neutral';
            const move = item.change === null || item.change === undefined ? '' : ` · Δ ${item.change >= 0 ? '+' : ''}${number(item.change, 2)}`;
            return `${item.name} ${tilt} (${item.score >= 0 ? '+' : ''}${number(item.score, 1)}${move})`;
        }).join('; ') + '.';
    }
    function currentCalendarMonth() {
        const d = new Date();
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
    }
    function monthName(ym) {
        if (!ym)
            return '—';
        try {
            return new Date(`${ym.slice(0, 7)}-01T00:00:00Z`).toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });
        }
        catch {
            return ym;
        }
    }
    function tipsBenchmark() {
        const fb = DATA.foreignBenchmarks && DATA.foreignBenchmarks.tips10y;
        if (!fb || !Number.isFinite(fb.value))
            return null;
        return { value: fb.value, date: fb.date || null, status: fb.status || 'benchmark' };
    }
    function computeGoldMonthlyBias() {
        const targetMonth = currentCalendarMonth();
        const observedReadings = {};
        const changes = {};
        GOLD_BIAS_DRIVERS.forEach(id => {
            const pair = getLatestIndicatorPair(id);
            observedReadings[id] = pair.curr;
            changes[id] = pair.curr !== null && pair.prev !== null ? pair.curr - pair.prev : null;
        });
        if (observedReadings.tips === null) {
            const tip = tipsBenchmark();
            if (tip)
                observedReadings.tips = tip.value;
        }
        if (observedReadings.fedfunds !== null) {
            observedReadings.fedfunds = observedReadings.fedfunds + state.exoSpreadShift / 100;
        }
        const forecast = service.forecast;
        let readings = observedReadings;
        let source = 'observed';
        let generatedAt = null;
        if (forecast && Array.isArray(forecast.predictions)) {
            const byId = Object.fromEntries(forecast.predictions.map(p => [p.id, p]));
            const predictedReadings = {};
            let used = 0;
            GOLD_BIAS_DRIVERS.forEach(id => {
                const p = byId[id];
                if (!p || typeof p.estimate !== 'number') {
                    predictedReadings[id] = observedReadings[id];
                    return;
                }
                predictedReadings[id] = id === 'fedfunds' ? p.estimate + state.exoSpreadShift / 100 : p.estimate;
                used += 1;
            });
            if (used) {
                readings = predictedReadings;
                source = 'forecast';
                generatedAt = forecast.generatedAt;
            }
        }
        const scores = scoreGoldDrivers(readings, changes);
        const bias = classifyGoldBias(scores.net);
        return {
            ...bias,
            ...scores,
            month: targetMonth,
            source,
            generatedAt
        };
    }
    async function freezeGoldBiasSnapshot(bias) {
        if (!bias || bias.bias === 'unavailable' || bias.net === null)
            return;
        const payload = {
            month: bias.month,
            bias: bias.bias,
            label: bias.label,
            net: bias.net,
            source: bias.source,
            frozenAt: new Date().toISOString(),
            items: bias.items.map(item => ({ id: item.id, name: item.name, value: item.value, change: item.change, score: item.score }))
        };
        try {
            if (window.electronAPI?.freezeGoldBias) {
                await window.electronAPI.freezeGoldBias(payload);
            }
            else if (service.connected && service.csrf) {
                await fetch('/api/gold-bias/freeze', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-Macro-Token': service.csrf },
                    body: JSON.stringify(payload)
                });
            }
        }
        catch (e) { }
    }
    function renderExogenous() {
        const market = terminalInsights.gold;
        const last = market?.candles?.at(-1);
        const bias = computeGoldMonthlyBias();
        freezeGoldBiasSnapshot(bias);
        const month = monthName(bias.month);
        const scoreText = bias.net === null ? '—' : `${bias.net >= 0 ? '+' : ''}${number(bias.net, 1)}`;
        const priceLine = last
            ? `${number(last.close)} <span class="gold-price-unit">USD / oz</span>`
            : '—';
        const feedLine = last
            ? `${escape(market.timeframe)} · ${market.stale ? 'stale feed' : 'live feed'}`
            : 'Waiting for gold feed';
        const driverRows = GOLD_BIAS_DRIVERS.map(id => {
            const source = DATA.series.find(s => s.id === id);
            const tip = id === 'tips' ? tipsBenchmark() : null;
            if (!source && !tip)
                return '';
            const reading = source ? summary(source) : { last: tip ? [tip.date || `${state.cutoff}-01`, tip.value] : null, delta: null };
            const name = source ? source.name : '10-year TIPS real yield';
            const valueText = source && reading.last
                ? escape(fmt(source, reading.last[1]))
                : tip
                    ? `${number(tip.value, 2)}%`
                    : '—';
            const metaText = reading.last
                ? `${escape(dateLabel(reading.last[0]))}${source && reading.delta !== null ? ` · ${escape(deltaLabel(source, reading.delta))}` : tip?.status ? ` · ${escape(tip.status)}` : ''}`
                : '—';
            const item = bias.items.find(x => x.id === id);
            const tilt = item
                ? item.score > 0.5 ? 'support' : item.score < -0.5 ? 'pressure' : 'neutral'
                : 'neutral';
            const tiltLabel = tilt === 'support' ? 'Supports' : tilt === 'pressure' ? 'Pressures' : 'Neutral';
            return `<div class="gold-driver-row" data-tilt="${tilt}">
        <div class="gold-driver-name">${escape(name)}${id === 'tips' || id === 'usd' ? `<span class="date-sub">${id === 'tips' ? 'Primary · real yield' : 'Primary · dollar'}</span>` : ''}</div>
        <div class="gold-driver-value">${valueText}</div>
        <div class="gold-driver-meta">${metaText}</div>
        <div class="gold-driver-tilt">${tiltLabel}</div>
      </div>`;
        }).join('');
        const funds = getLatestIndicatorPair('fedfunds').curr;
        const scenarioNote = state.exoSpreadShift
            ? `Rate scenario ${state.exoSpreadShift > 0 ? '+' : ''}${state.exoSpreadShift} bps · Fed Funds ${funds === null ? '—' : number(funds) + '%'} → ${funds === null ? '—' : number(funds + state.exoSpreadShift / 100) + '%'}`
            : '';
        $('exo-pairs-container').innerHTML = `
      <article class="gold-relative-card">
        <header class="gold-hero">
          <div class="gold-hero-main">
            <div class="gold-hero-symbol">XAU/USD</div>
            <div class="gold-hero-price">${priceLine}</div>
            <div class="gold-hero-feed">${feedLine}</div>
          </div>
          <div class="gold-hero-bias">
            <div class="gold-hero-month">${escape(month)}</div>
            <div class="gold-hero-stance ${bias.pill}">${escape(bias.label)}</div>
            <div class="gold-hero-score">Score ${scoreText}</div>
          </div>
        </header>
        <p class="gold-hero-desc">${escape(bias.desc)}</p>
        <p class="gold-hero-why">${escape(goldBiasReason(bias.items))}</p>
        <div class="gold-drivers">
          <div class="gold-drivers-label">US drivers</div>
          ${driverRows || '<div class="gold-driver-empty">No driver readings at this cutoff.</div>'}
        </div>
        <footer class="gold-relative-footer">
          <div class="gold-relative-notes">
            ${scenarioNote ? `<span>${escape(scenarioNote)}</span>` : '<span>Bias uses current calendar month · driver dates can lag</span>'}
          </div>
          <button id="relative-open-gold" class="btn-secondary">Open chart</button>
        </footer>
      </article>`;
        $('relative-open-gold').addEventListener('click', () => switchView('technical'));
        renderSourceStatus();
    }
    // -------------------------------------------------------------------------
    // VIEW 4: INDICATOR OBSERVATORY & TIME SERIES CHART
    // -------------------------------------------------------------------------
    function summary(s) {
        const points = s.points.filter(p => p[0].slice(0, 7) <= state.cutoff);
        const last = points.at(-1);
        if (!last)
            return { points, last: null, percentile: null, delta: null, history: [] };
        const prev = points.at(-2);
        const delta = prev && monthShift(prev[0], s.step).slice(0, 7) === last[0].slice(0, 7) ? last[1] - prev[1] : null;
        const historyStart = state.history === 'all' ? null : monthShift(last[0], -120).slice(0, 7);
        const history = historyStart === null ? points : points.filter(p => p[0].slice(0, 7) > historyStart);
        const percentile = (100 * history.filter(p => p[1] <= last[1]).length) / history.length;
        return { points, last, delta, percentile, history };
    }
    const deltaLabel = (s, d) => d === null ? 'Change unavailable' : `${Math.abs(d) < 1e-8 ? '→' : d > 0 ? '↑' : '↓'} ${number(Math.abs(d), s.decimals)} ${changeUnit(s)}`;
    function spark(s, points) {
        const p = points.slice(-24);
        if (p.length < 2)
            return '<span class="value-sub">Insufficient data</span>';
        const ys = p.map(x => x[1]), lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
        const t0 = Date.parse(p[0][0]), dt = Date.parse(p.at(-1)[0]) - t0 || 1;
        let path = '';
        p.forEach((a, i) => {
            const broken = i && monthShift(p[i - 1][0], s.step).slice(0, 7) !== a[0].slice(0, 7);
            path += `${i && !broken ? 'L' : 'M'}${(2 + 86 * (Date.parse(a[0]) - t0) / dt).toFixed(1)},${(24 - 20 * (a[1] - lo) / span).toFixed(1)} `;
        });
        return `<svg class="sparkline-svg" viewBox="0 0 90 26" preserveAspectRatio="none"><path d="${path}" fill="none" stroke="var(--accent-cyan)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
    }
    function renderRows() {
        let visible = DATA.series.filter(s => state.group === 'All indicators' || s.group === state.group);
        const q = state.obsSearch.trim().toLowerCase();
        if (q) {
            visible = visible.filter(s => s.name.toLowerCase().includes(q) || s.group.toLowerCase().includes(q) || s.id.toLowerCase().includes(q));
        }
        // Compute each summary once for sorting and rendering.
        const summaries = new Map(visible.map(s => [s, summary(s)]));
        // Sort visible indicators
        visible.sort((a, b) => {
            const sumA = summaries.get(a);
            const sumB = summaries.get(b);
            let comp = 0;
            if (state.obsSortCol === 'name')
                comp = a.name.localeCompare(b.name);
            if (state.obsSortCol === 'val')
                comp = (sumA.last ? sumA.last[1] : 0) - (sumB.last ? sumB.last[1] : 0);
            if (state.obsSortCol === 'rank')
                comp = (sumA.percentile || 0) - (sumB.percentile || 0);
            return state.obsSortAsc ? comp : -comp;
        });
        $('count').textContent = `${visible.length} indicators`;
        let html = '';
        groups.filter(g => visible.some(s => s.group === g)).forEach(g => {
            html += `<tr class="scorecard-group-row"><td colspan="4" style="padding-left: 16px;">${g.toUpperCase()}</td></tr>`;
            visible.filter(s => s.group === g).forEach(s => {
                const r = summaries.get(s);
                const age = r.last ? (new Date() - new Date(r.last[0])) / 86400000 : 0;
                const status = s.status === 'refresh_failed' ? ' · refresh failed' : age > (s.step === 3 ? 220 : 100) ? ' · older reading' : s.status === 'manual_snapshot' ? ' · manual snapshot' : '';
                html += `
          <tr class="indicator-row ${s.id === state.selected ? 'selected' : ''}" data-id="${s.id}">
            <td>
              <button class="indicator-name-btn indicator-button" data-id="${s.id}">${escape(s.name)}</button>
              <span class="date-sub">${r.last ? dateLabel(r.last[0]) : 'No observation'}</span>${sourceBadge(s)}
            </td>
            <td>
              <span class="value-main">${r.last ? fmt(s, r.last[1]) : '—'}</span>
              <span class="value-sub">${r.last ? deltaLabel(s, r.delta) : ''}</span>
            </td>
            <td>${spark(s, r.points)}</td>
            <td>
              <div class="rank-cell">
                <div class="rank-track-bar"><div class="rank-track-fill" style="width: ${r.percentile || 0}%;"></div></div>
                <span>${r.last ? number(r.percentile, 0) + '%' : '—'}</span>
              </div>
            </td>
          </tr>
        `;
            });
        });
        if (!html) {
            html = '<tr><td colspan="4" style="text-align: center; color: var(--text-muted); padding: 30px;">No matching indicators found.</td></tr>';
        }
        $('rows').innerHTML = html;
        document.querySelectorAll('.indicator-row').forEach(row => {
            row.addEventListener('click', () => {
                state.selected = row.dataset.id;
                renderRows();
                renderDetail();
            });
        });
    }
    function renderChart(s, r) {
        const root = $('chart');
        if (!r.last) {
            root.innerHTML = '<div style="padding: 40px; text-align: center; color: var(--text-muted);">No observations before this cutoff.</div>';
            $('chart-period').textContent = '';
            $('chart-readout').textContent = '';
            return;
        }
        const points = state.years === 'all' ? r.points : r.points.filter(p => p[0] >= monthShift(r.last[0], -12 * Number(state.years)));
        const width = Math.max(root.clientWidth, 280), height = root.clientHeight || 220, L = 46, R = 12, T = 14, B = 28;
        const plotW = width - L - R, plotH = height - T - B;
        let low = Math.min(...points.map(p => p[1])), high = Math.max(...points.map(p => p[1]));
        const reference = ['ism', 'services'].includes(s.id) ? 50 : ['cpi', 'core_cpi'].includes(s.id) ? 2.0 : null;
        if (reference !== null) {
            low = Math.min(low, reference);
            high = Math.max(high, reference);
        }
        const pad = (high - low || Math.abs(high) * 0.1 || 1) * 0.1;
        low -= pad;
        high += pad;
        const start = Date.parse(points[0][0]), end = Date.parse(points.at(-1)[0]);
        const x = d => L + (end === start ? plotW / 2 : (Date.parse(d) - start) / (end - start) * plotW);
        const y = v => T + (high - v) / (high - low) * plotH;
        let path = '';
        points.forEach((p, i) => {
            const gap = i && monthShift(points[i - 1][0], s.step).slice(0, 7) !== p[0].slice(0, 7);
            path += `${i && !gap ? 'L' : 'M'}${x(p[0]).toFixed(2)},${y(p[1]).toFixed(2)} `;
        });
        let grid = '';
        for (let i = 0; i < 4; i++) {
            const v = low + (high - low) * i / 3;
            grid += `<line x1="${L}" x2="${width - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--chart-grid)"/><text x="${L - 6}" y="${y(v) + 3}" text-anchor="end" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">${number(v, Math.abs(high - low) < 2 ? 2 : Math.abs(high - low) > 100 ? 0 : 1)}</text>`;
        }
        const dates = [points[0][0], points[Math.floor((points.length - 1) / 2)][0], points.at(-1)[0]];
        const ticks = [...new Set(dates)].map((d, i, arr) => `<text x="${x(d)}" y="${height - 6}" text-anchor="${i === 0 ? 'start' : i === arr.length - 1 ? 'end' : 'middle'}" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">${dateLabel(d)}</text>`).join('');
        root.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" role="img">
        ${grid}
        ${reference === null ? '' : `<line x1="${L}" x2="${width - R}" y1="${y(reference)}" y2="${y(reference)}" stroke="var(--bearish)" stroke-dasharray="3 4"/><text x="${L + 5}" y="${y(reference) - 4}" fill="var(--bearish)" font-size="10" font-family="var(--font-mono)">Ref: ${reference}</text>`}
        <path d="${path}" stroke="var(--accent-cyan)" stroke-width="2.2" fill="none"/>
        <circle cx="${x(points.at(-1)[0])}" cy="${y(points.at(-1)[1])}" r="4" fill="var(--accent-cyan)"/>
        ${ticks}
        <g id="hover" visibility="hidden">
          <line id="hover-line" y1="${T}" y2="${height - B}" stroke="var(--text-secondary)" stroke-dasharray="3 3"/>
          <circle id="hover-dot" r="4.5" fill="var(--accent-cyan)" stroke="#ffffff" stroke-width="2"/>
        </g>
        <rect x="${L}" y="${T}" width="${plotW}" height="${plotH}" fill="transparent" id="chart-hit" style="cursor: crosshair;"/>
      </svg>
    `;
        $('chart-period').textContent = `${s.unit} · ${points.length.toLocaleString()} observations`;
        const setPoint = i => {
            const p = points[i];
            $('hover').setAttribute('visibility', 'visible');
            $('hover-line').setAttribute('x1', x(p[0]));
            $('hover-line').setAttribute('x2', x(p[0]));
            $('hover-dot').setAttribute('cx', x(p[0]));
            $('hover-dot').setAttribute('cy', y(p[1]));
            $('chart-readout').textContent = `${dateLabel(p[0])} · ${fmt(s, p[1])} ${unitLabel(s)}`;
        };
        const inspectPoint = e => {
            const bx = root.getBoundingClientRect(), px = e.clientX - bx.left;
            let closest = 0;
            points.forEach((p, i) => {
                if (Math.abs(x(p[0]) - px) < Math.abs(x(points[closest][0]) - px))
                    closest = i;
            });
            setPoint(closest);
        };
        const hit = $('chart-hit');
        if (hit) {
            hit.addEventListener('pointermove', inspectPoint);
            hit.addEventListener('pointerdown', inspectPoint);
        }
        $('chart-readout').textContent = 'Hover or tap to inspect history';
    }
    function renderDetail() {
        const s = DATA.series.find(x => x.id === state.selected) || DATA.series[0];
        const r = summary(s);
        $('detail-group').textContent = s.group.toUpperCase();
        $('frequency').textContent = s.frequency || (s.step === 3 ? 'Quarterly' : 'Monthly');
        $('detail-title').textContent = s.name;
        $('detail-value').textContent = r.last ? fmt(s, r.last[1]) : '—';
        $('detail-unit').textContent = unitLabel(s);
        $('detail-change').textContent = r.last ? `${deltaLabel(s, r.delta)} vs previous observation` : 'No data before cutoff.';
        $('detail-percentile').textContent = r.last ? `${number(r.percentile, 1)}%` : '—';
        $('detail-date').textContent = r.last ? dateLabel(r.last[0]) : '—';
        $('rank-context').textContent = r.last ? `${r.history.length.toLocaleString()} observations · ${state.history === 'all' ? 'Full Historical Sample' : 'Trailing 10-Year Sample'}` : '';
        $('description').textContent = s.note;
        $('provenance').innerHTML = `
      <p>${sourceBadge(s)} · ${escape(formatTimestamp(s.retrievedAt))} retrieved / verified</p>
      <p><strong>Provider:</strong> ${escape(s.provider || DATA.source)} · ${escape(s.seriesId || s.sheet)}</p>
      <p><strong>Transform:</strong> ${escape(s.transform)} · <strong>Unit:</strong> ${escape(s.unit)}</p>
      ${r.last ? `<p><strong>Raw Value:</strong> ${number(r.last[3], 4)} (${r.last[0]})</p>` : ''}
      <p style="margin-top: 6px;"><a href="${s.url}" target="_blank" rel="noopener noreferrer">Official Source Reference <i data-lucide="external-link" style="width: 11px; height: 11px; vertical-align: middle;"></i></a></p>
    `;
        renderChart(s, r);
    }
    // -------------------------------------------------------------------------
    // INTELLIGENT ENGINE FORECAST & NOWCAST
    // -------------------------------------------------------------------------
    function showForecast(result) {
        service.forecast = result;
        updateAllTimestamps();
        if (state.view === 'exogenous')
            renderExogenous();
        if (!result)
            return;
        if (state.view === 'accuracy')
            renderAnalytics();
        const rows = result.predictions.map(p => {
            const s = DATA.series.find(x => x.id === p.id);
            if (!s)
                return '';
            const actual = s.points.find(x => x[0] === p.target_date);
            return `
        <tr>
          <td><strong>${escape(p.name)}</strong><span class="date-sub">${dateLabel(p.target_date)}</span></td>
          <td style="color: var(--accent-purple); font-weight: 700; font-family: var(--font-mono);">${fmt(s, p.estimate)}<span class="date-sub">Range ${fmt(s, p.low)} to ${fmt(s, p.high)}</span></td>
          <td style="font-family: var(--font-mono);">${fmt(s, p.baseline)}<span class="date-sub">Baseline MAE: ${number(p.baseline_mae, s.decimals)}</span></td>
          <td style="font-family: var(--font-mono);">${actual ? `Published: <strong>${fmt(s, actual[1])}</strong>` : '<span class="badge-pill">Awaiting Release</span>'}</td>
          <td><span style="font-size: 11px; color: var(--text-secondary); line-height: 1.4;">${escape(sanitizeEngineText(p.reason))}</span></td>
        </tr>
      `;
        }).join('');
        const displayModel = 'Intelligent Engine';
        $('forecast-results').innerHTML = `
      <div style="margin-bottom: 14px; font-size: 12px; background: var(--bg-inset); padding: 12px 16px; border-radius: var(--radius-sm); border: 1px solid var(--border);">
        <div style="font-weight: 700; color: var(--text-highlight); margin-bottom: 4px;">${displayModel} · Generated ${escape(result.generatedAt)}</div>
        <p style="margin: 0; color: var(--text-secondary);">${escape(sanitizeEngineText(result.outlook))}</p>
      </div>
      <div class="table-scroll"><table class="indicators-table"><thead><tr><th>Indicator / Target</th><th>Intelligent Forecast</th><th>Persistence Baseline</th><th>Outcome</th><th>Rationale</th></tr></thead><tbody>${rows}</tbody></table></div>
    `;
    }
    async function connectService() {
        // If inside Electron
        if (window.electronAPI) {
            service.connected = true;
            service.keyConfigured = true;
            service.model = 'Intelligent Engine';
            $('connection-status').innerHTML = '<span style="color: var(--bullish);">● Quantra Terminal Ready · Local FRED & Intelligent Engine Connected</span>';
            $('refresh').disabled = false;
            $('predict').disabled = false;
            try {
                const savedForecast = await window.electronAPI.getForecast();
                if (savedForecast)
                    showForecast(savedForecast);
            }
            catch (e) { }
            return;
        }
        // If served via web HTTP
        if (location.protocol === 'file:') {
            $('connection-status').textContent = 'Open via http://127.0.0.1:8765 or Electron for live FRED updates and Intelligent Engine forecasting.';
            return;
        }
        try {
            const response = await fetch('/api/status');
            const r = await response.json();
            Object.assign(service, { connected: true, keyConfigured: r.keyConfigured, csrf: r.csrf, model: 'Intelligent Engine' });
            $('connection-status').innerHTML = `<span style="color: var(--bullish);">● Connected to Backend · Intelligent Engine</span>`;
            $('refresh').disabled = false;
            $('predict').disabled = !r.keyConfigured;
            const fRes = await fetch('/api/forecast');
            const f = await fRes.json();
            if (f.forecast)
                showForecast(f.forecast);
        }
        catch {
            $('connection-status').textContent = 'Local server unavailable.';
        }
    }
    // -------------------------------------------------------------------------
    // VIEW 5: ECONOMIC CALENDAR
    // -------------------------------------------------------------------------
    let calendarData = null;
    let calendarRequest = null;
    let calendarRefreshError = '';
    let calendarRenderPending = false;
    const eventResearchCache = new Map();
    const activeEventResearch = new Set();
    async function fetchCalendar() {
        if (calendarRequest)
            return calendarRequest;
        calendarRequest = (async () => {
            try {
                let result;
                if (window.electronAPI)
                    result = await window.electronAPI.getCalendar();
                else {
                    const response = await fetch('/api/calendar');
                    result = await response.json();
                    if (!response.ok)
                        throw new Error(result?.error || 'Calendar refresh failed.');
                }
                if (result?.error || !Array.isArray(result?.events))
                    throw new Error(result?.error || 'The calendar returned an invalid response.');
                calendarData = result;
                calendarRefreshError = '';
                return true;
            }
            catch (err) {
                calendarRefreshError = `Refresh failed: ${err.message}. Showing the last received data.`;
                if (!calendarData || calendarData.error)
                    calendarData = { error: err.message };
                return false;
            }
            finally {
                calendarRequest = null;
                updateAllTimestamps();
                renderDailyBriefing();
                renderSourceStatus();
            }
        })();
        return calendarRequest;
    }
    function refreshVisibleCalendar() {
        if (state.view === 'calendar' && document.visibilityState !== 'hidden')
            renderCalendar(true);
    }
    setInterval(refreshVisibleCalendar, 60000);
    window.addEventListener('focus', refreshVisibleCalendar);
    document.addEventListener('visibilitychange', refreshVisibleCalendar);
    async function renderAccuracy() {
        const container = $('accuracy-content');
        if (!container)
            return;
        try {
            const result = window.electronAPI
                ? await window.electronAPI.getAccuracy()
                : await (await fetch('/api/accuracy')).json();
            if (result.error)
                throw new Error(result.error);
            const metric = (v, unit) => v === null || v === undefined ? '—' : `${number(v, 3)} ${escape(unit || '')}`;
            const pending = result.events.filter(r => r.actual === null && Date.parse(r.scheduledAt) <= Date.now());
            container.innerHTML = `
        <p>${result.scored} scored · ${result.pending} pending. The first prediction completed before each release is frozen; re-analysis cannot overwrite it.</p>
        <p class="accuracy-note">Actuals are first recorded values from the calendar provider or your source entry, not guaranteed first-release vintages. AI post-mortems are excluded. Bias = prediction minus actual. Comparisons with consensus use the same releases.</p>
        ${result.groups.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release</th><th>Scored</th><th>Mean absolute error</th><th>Bias</th><th>AI / consensus MAE (paired)</th></tr></thead><tbody>${result.groups.map(g => `<tr><td>${escape(g.title)}</td><td>${g.count}</td><td>${metric(g.mae, g.unit)}</td><td>${metric(g.bias, g.unit)}</td><td>${metric(g.pairedModelMae, g.unit)} / ${metric(g.consensusMae, g.unit)} (${g.consensusCount})</td></tr>`).join('')}</tbody></table></div>` : '<p>No scored predictions yet. New numeric pre-release predictions will appear here.</p>'}
        ${result.events.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release / scheduled</th><th>Frozen prediction</th><th>Consensus</th><th>Actual / source</th><th>Absolute error</th></tr></thead><tbody>${result.events.map(r => `<tr><td>${escape(r.title)}<br><small>${escape(formatTimestamp(r.scheduledAt))}</small></td><td>${escape(r.prediction)}<br><small>${escape(formatTimestamp(r.predictedAt))} · ${r.groundingStatus === 'grounded' ? 'Search-grounded' : 'Unverified'}</small></td><td>${escape(r.consensus || '—')}</td><td>${r.actual === null ? 'Pending' : `${escape(r.actual)}<br><a href="${escape(r.actualSource)}" target="_blank" rel="noopener noreferrer">${escape(r.actualSourceKind)}</a>`}</td><td>${metric(r.absoluteError, r.errorUnit)}</td></tr>`).join('')}</tbody></table></div>` : ''}
        ${pending.length ? `<form id="accuracy-form" class="accuracy-form"><label>Released event<select id="accuracy-event" required>${pending.map(r => `<option value="${escape(r.eventId)}">${escape(r.title)} · ${escape(formatTimestamp(r.scheduledAt))}</option>`).join('')}</select></label><label>Actual with unit<input id="accuracy-actual" placeholder="e.g. 150K or 0.3%" maxlength="100" required></label><label>Release source URL<input id="accuracy-source" type="url" placeholder="https://…" maxlength="2000" required></label><button class="btn-secondary" type="submit">Record actual</button><p class="accuracy-note">Check the release and units carefully. This freezes the first-recorded actual.</p></form>` : ''}
      `;
            const form = $('accuracy-form');
            if (form)
                form.addEventListener('submit', async (e) => {
                    e.preventDefault();
                    const button = form.querySelector('button');
                    button.disabled = true;
                    try {
                        const eventId = $('accuracy-event').value;
                        const actual = $('accuracy-actual').value;
                        const sourceUrl = $('accuracy-source').value;
                        let saved;
                        if (window.electronAPI)
                            saved = await window.electronAPI.recordActual(eventId, actual, sourceUrl);
                        else {
                            const status = await (await fetch('/api/status')).json();
                            saved = await (await fetch('/api/accuracy/actual', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Macro-Token': status.csrf }, body: JSON.stringify({ eventId, actual, sourceUrl }) })).json();
                        }
                        if (saved.error)
                            throw new Error(saved.error);
                        showToast('Actual recorded. Accuracy updated.', 'success');
                        await renderAccuracy();
                    }
                    catch (err) {
                        showToast(err.message, 'error');
                    }
                    finally {
                        button.disabled = false;
                    }
                });
        }
        catch (err) {
            container.textContent = `Accuracy tracker unavailable: ${err.message}`;
        }
    }
    async function renderCalendar(refresh = false) {
        const tbody = $('calendar-rows');
        if (!tbody)
            return false;
        let refreshed = true;
        if (refresh || !calendarData) {
            if (!calendarData)
                tbody.innerHTML = '<tr><td colspan="11" style="text-align: center; color: var(--text-muted); padding: 30px;"><i data-lucide="refresh-cw" class="spin" style="width: 14px; height: 14px; vertical-align: middle; margin-right: 6px;"></i> Fetching economic calendar...</td></tr>';
            if (typeof lucide !== 'undefined') {
                try {
                    lucide.createIcons();
                }
                catch (e) { }
            }
            refreshed = await fetchCalendar();
        }
        if (!$('accuracy-form')?.contains?.(document.activeElement))
            renderAccuracy();
        if (calendarData.error) {
            tbody.innerHTML = `<tr><td colspan="11" style="text-align: center; color: var(--bearish); padding: 30px;">Error: ${escape(calendarData.error)}</td></tr>`;
            return false;
        }
        // Keep the analysis controls stable while an explicit research request is running.
        if (activeEventResearch.size) {
            calendarRenderPending = true;
            return refreshed;
        }
        calendarRenderPending = false;
        let events = calendarData.events || [];
        // Filter by period and release status.
        const now = new Date();
        const nowMs = now.getTime();
        const todayLocal = now.toLocaleDateString('en-CA');
        const todayUTC = now.toISOString().slice(0, 10);
        const todayET = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(now);
        const tmrw = new Date(now.getTime() + 86400000);
        const tmrwLocal = tmrw.toLocaleDateString('en-CA');
        const tmrwUTC = tmrw.toISOString().slice(0, 10);
        const tmrwET = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(tmrw);
        // Upcoming only is optional; the default view keeps released values visible.
        if (state.calUpcomingOnly) {
            events = events.filter(ev => {
                if (ev.timeKnown) {
                    return new Date(ev.date).getTime() > nowMs;
                }
                const evDateET = ev.dateET || ev.date.slice(0, 10);
                return evDateET >= todayET;
            });
        }
        if (state.calReleasedOnly) {
            events = events.filter(ev => ev.timeKnown
                && new Date(ev.date).getTime() <= nowMs
                && String(ev.actual ?? '').trim() !== '');
        }
        if (state.calPeriod === 'today') {
            events = events.filter(ev => {
                const evDateET = ev.dateET || ev.date.slice(0, 10);
                const evLocal = new Date(ev.date).toLocaleDateString('en-CA');
                return evDateET === todayET || evDateET === todayLocal || evDateET === todayUTC || evLocal === todayLocal;
            });
        }
        else if (state.calPeriod === 'tomorrow') {
            events = events.filter(ev => {
                const evDateET = ev.dateET || ev.date.slice(0, 10);
                const evLocal = new Date(ev.date).toLocaleDateString('en-CA');
                return evDateET === tmrwET || evDateET === tmrwLocal || evDateET === tmrwUTC || evLocal === tmrwLocal;
            });
        }
        // Filter by Impact
        if (state.calImpact === 'high') {
            events = events.filter(ev => ev.impact === 'High');
        }
        else if (state.calImpact === 'med-high') {
            events = events.filter(ev => ev.impact === 'High' || ev.impact === 'Medium');
        }
        else if (state.calImpact === 'low') {
            events = events.filter(ev => ev.impact === 'Low');
        }
        // Filter by Search Query
        const q = state.calSearch.trim().toLowerCase();
        if (q) {
            events = events.filter(ev => ev.title.toLowerCase().includes(q) || ev.impact.toLowerCase().includes(q));
        }
        if (!events.length) {
            tbody.innerHTML = '<tr><td colspan="11" style="text-align: center; color: var(--text-muted); padding: 30px;">No scheduled events matching current filters.</td></tr>';
            return refreshed;
        }
        const html = events.map(ev => {
            const d = new Date(ev.date);
            const actual = String(ev.actual ?? '').trim();
            const actualSourceUrl = ev.actualSourceUrl || ev.sourceUrl || '';
            const actualTitle = `${ev.actualSource || calendarData.source || 'Calendar provider'}${ev.actualFetchedAt ? ` · received ${formatTimestamp(ev.actualFetchedAt)}` : ''}`;
            const actualContent = actual && /^https:\/\//i.test(actualSourceUrl)
                ? `<a href="${escape(actualSourceUrl)}" target="_blank" rel="noopener noreferrer" title="${escape(actualTitle)}">${escape(actual)}</a>`
                : escape(actual);
            const day = d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
            const timeLocal = ev.timeKnown ? d.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' }) : 'Tentative';
            let countdown = '';
            if (ev.timeKnown) {
                const diffMs = d.getTime() - nowMs;
                if (diffMs > 0) {
                    const diffMins = Math.floor(diffMs / 60000);
                    if (diffMins < 60) {
                        countdown = `<span class="cal-countdown-soon">in ${diffMins}m</span>`;
                    }
                    else if (diffMins < 1440) {
                        const diffHours = Math.floor(diffMins / 60);
                        countdown = `<span class="cal-countdown-later">in ${diffHours}h</span>`;
                    }
                }
                else {
                    countdown = `<span class="cal-countdown-released">${actual ? 'Released' : 'Scheduled time passed'}</span>`;
                }
            }
            const impactClass = ev.impact === 'High' ? 'impact-badge-high' : ev.impact === 'Medium' ? 'impact-badge-med' : 'impact-badge-low';
            const isPast = ev.timeKnown ? (d.getTime() <= nowMs) : (ev.dateET ? ev.dateET < todayET : false);
            return `
        <tr class="cal-row">
          <td class="cal-cell-datetime">
            <div class="cal-date-label">${day}</div>
            <div class="cal-time-sub">
              <span>${timeLocal}</span>
              ${countdown}
            </div>
          </td>
          <td class="cal-cell-event">
            <a href="${escape(ev.sourceUrl)}" target="_blank" class="cal-event-title">${escape(ev.title)}</a>
            <div class="cal-event-meta">
              <span class="cal-currency-tag">${escape(ev.currency || 'USD')}</span>
            </div>
          </td>
          <td class="cal-cell-impact"><span class="${impactClass}">${escape(ev.impact)}</span></td>
          <td class="cal-cell-mono cal-cell-prev">${escape(ev.previous || '—')}</td>
          <td class="cal-cell-mono cal-cell-forecast">${escape(ev.consensus || '—')}</td>
          <td class="cal-cell-mono" title="${escape(actual ? actualTitle : isPast ? 'The scheduled time has passed; a released value has not been received from the source.' : 'Awaiting the scheduled release.')}">${actualContent || (isPast ? 'Pending' : '—')}</td>
          <td class="cal-cell-mono">${escape(calendarSurprise(ev.actual, ev.consensus))}</td>
          <td id="pred-cell-${ev.id}" class="cal-cell-pred">
            <span class="cal-empty-dash">—</span>
          </td>
          <td id="status-cell-${ev.id}" class="cal-cell-status" title="Awaiting a clear post-release AI prediction outcome."></td>
          <td id="gold-cell-${ev.id}" class="cal-cell-gold">
            <span class="cal-empty-dash">—</span>
          </td>
          <td id="research-cell-${ev.id}" class="cal-cell-action" style="text-align: right;">
            <button class="cal-action-btn ${isPast ? 'cal-action-why' : 'cal-action-predict'}" onclick="window.analyzeEvent('${ev.id}')" title="${isPast ? 'Run post-release analysis on actual number and why prediction was wrong/right' : 'Analyze release with Intelligent Engine'}">
              <i data-lucide="${isPast ? 'help-circle' : 'sparkles'}"></i>
              <span>${isPast ? 'Why Wrong?' : 'Predict'}</span>
            </button>
          </td>
        </tr>
      `;
        }).join('');
        tbody.innerHTML = html;
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons({ root: tbody });
            }
            catch (e) { }
        }
        // Check cached event research
        events.forEach(async (ev) => {
            if (eventResearchCache.has(ev.id)) {
                updateResearchCell(ev.id, eventResearchCache.get(ev.id), false);
                return;
            }
            try {
                const saved = await getSavedEventResearch(ev.id);
                if (!activeEventResearch.has(ev.id) && !eventResearchCache.has(ev.id) && hasSavedEventResearch(saved)) {
                    updateResearchCell(ev.id, saved, false);
                }
            }
            catch { }
        });
        return refreshed;
    }
    window.analyzeEvent = async function (eventId) {
        if (activeEventResearch.has(eventId))
            return;
        activeEventResearch.add(eventId);
        const cell = $(`research-cell-${eventId}`);
        const predCell = $(`pred-cell-${eventId}`);
        const goldCell = $(`gold-cell-${eventId}`);
        let ev = null;
        if (calendarData && Array.isArray(calendarData.events)) {
            ev = calendarData.events.find((e) => e.id === eventId);
        }
        const isPast = ev ? (ev.timeKnown ? (new Date(ev.date).getTime() <= Date.now()) : (ev.dateET ? ev.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()) : false)) : false;
        if (predCell) {
            predCell.innerHTML = `<span style="color: var(--accent-cyan); font-size: 10px; font-family: var(--font-mono);"><i data-lucide="refresh-cw" class="spin" style="width: 10px; height: 10px; vertical-align: middle; margin-right: 3px;"></i> ${isPast ? 'Researching release...' : 'Estimating...'}</span>`;
        }
        if (goldCell) {
            goldCell.innerHTML = '<span style="color: var(--text-muted); font-size: 10px; font-family: var(--font-mono);"><i data-lucide="refresh-cw" class="spin" style="width: 10px; height: 10px; vertical-align: middle; margin-right: 3px;"></i> Forecasting...</span>';
        }
        if (cell) {
            cell.innerHTML = `<span style="color: var(--text-muted); font-size: 11px;"><i data-lucide="refresh-cw" class="spin" style="width: 12px; height: 12px; vertical-align: middle; margin-right: 4px;"></i> ${isPast ? 'Forensic error analysis...' : 'Analyzing with Intelligent Engine...'}</span>`;
        }
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons();
            }
            catch (e) { }
        }
        try {
            if (!window.electronAPI)
                throw new Error('Event Research requires Electron environment.');
            const res = await window.electronAPI.researchEvent(eventId);
            if (res.error)
                throw new Error(res.error);
            updateResearchCell(eventId, res, true);
            renderAccuracy();
            showToast(isPast ? 'Post-release error analysis completed' : 'Intelligent analysis completed', 'success', 'Intelligent Engine');
        }
        catch (err) {
            if (cell)
                cell.innerHTML = `<span style="color: var(--bearish); font-size: 10px;">Error: ${escape(err.message)}</span>`;
            if (predCell)
                predCell.innerHTML = '<span style="color: var(--bearish); font-family: var(--font-mono); font-size: 11px;">—</span>';
            if (goldCell)
                goldCell.innerHTML = '<span style="color: var(--bearish); font-family: var(--font-mono); font-size: 11px;">—</span>';
            setTimeout(() => {
                if (cell) {
                    cell.innerHTML = `<button class="btn-secondary" onclick="window.analyzeEvent('${eventId}')" style="font-size: 10px; padding: 4px 8px;"><i data-lucide="${isPast ? 'help-circle' : 'sparkles'}" style="width: 11px; height: 11px; vertical-align: middle;"></i> Retry</button>`;
                    if (typeof lucide !== 'undefined') {
                        try {
                            lucide.createIcons({ root: cell });
                        }
                        catch (e) { }
                    }
                }
            }, 3000);
        }
        finally {
            activeEventResearch.delete(eventId);
            if (calendarRenderPending && !activeEventResearch.size)
                renderCalendar();
        }
    };
    function extractPredictedValue(r) {
        if (!r)
            return '';
        if (r.predictedValue && typeof r.predictedValue === 'string') {
            return r.predictedValue.trim();
        }
        if (Array.isArray(r.blocks)) {
            for (let i = 0; i < r.blocks.length; i++) {
                const b = r.blocks[i];
                if (b && b.kind === 'heading' && /exact|prediction|forecast/i.test(b.text || '')) {
                    const nextB = r.blocks[i + 1];
                    if (nextB && nextB.kind === 'paragraph' && nextB.text) {
                        const val = nextB.text.replace(/^(?:exact\s*(?:prediction|value|forecast)\s*:?\s*)/i, '').trim();
                        const token = val.match(/^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)/);
                        if (token && token[1])
                            return token[1].trim();
                        if (val.length < 25)
                            return val;
                    }
                }
            }
            for (const b of r.blocks) {
                if (b && b.kind === 'paragraph' && b.text) {
                    const m = b.text.match(/(?:centers near|estimate of|estimate is|forecast of|forecast is|point estimate of|estimate centers near)\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)/i);
                    if (m && m[1])
                        return m[1].trim();
                    if (/\bhawkish(?:\s+bias)?\b/i.test(b.text))
                        return 'Hawkish';
                    if (/\bdovish(?:\s+bias)?\b/i.test(b.text))
                        return 'Dovish';
                }
            }
        }
        return '';
    }
    function extractGoldDirection(r) {
        if (!r)
            return '';
        if (r.goldDirection && typeof r.goldDirection === 'string') {
            return r.goldDirection.trim();
        }
        if (Array.isArray(r.blocks)) {
            for (let i = 0; i < r.blocks.length; i++) {
                const b = r.blocks[i];
                if (b && b.kind === 'heading' && /gold/i.test(b.text || '')) {
                    for (let j = i + 1; j < Math.min(i + 3, r.blocks.length); j++) {
                        const nextB = r.blocks[j];
                        if (nextB && nextB.kind === 'paragraph' && nextB.text) {
                            const val = nextB.text.toLowerCase();
                            if (/\b(?:bullish|up|rally|higher|gain)\b/i.test(val))
                                return 'Bullish (Up)';
                            if (/\b(?:bearish|down|drop|lower|fall)\b/i.test(val))
                                return 'Bearish (Down)';
                            if (/\b(?:neutral|sideways|range)\b/i.test(val))
                                return 'Neutral';
                        }
                    }
                }
            }
            for (const b of r.blocks) {
                if (b && b.kind === 'paragraph' && b.text) {
                    const val = b.text.toLowerCase();
                    if (/\b(?:weaker usd|weigh on the usd|pressuring the dollar|rate cuts|softer dollar|dovish)\b/i.test(val)) {
                        return 'Bullish (Up)';
                    }
                    if (/\b(?:supportive catalyst for the us dollar|boost the usd|hawkish|pushing treasury yields higher|stronger dollar)\b/i.test(val)) {
                        return 'Bearish (Down)';
                    }
                }
            }
        }
        return '';
    }
    function formatResearchContent(data) {
        if (!data)
            return 'No pre-release analysis generated yet.';
        if (typeof data === 'string')
            return escape(data);
        const r = (data && data.research) ? data.research : data;
        if (!r)
            return 'No pre-release analysis generated yet.';
        if (typeof r === 'string')
            return escape(r);
        if (r.prediction && typeof r.prediction === 'string')
            return escape(r.prediction);
        if (Array.isArray(r.blocks) && r.blocks.length > 0) {
            let scenario = '';
            let usdImpact = '';
            const otherPoints = [];
            let currentSection = '';
            for (const b of r.blocks) {
                if (!b)
                    continue;
                if (b.kind === 'heading') {
                    currentSection = (b.text || '').toLowerCase();
                }
                else if (b.kind === 'paragraph') {
                    const t = (b.text || '').trim();
                    if (!t)
                        continue;
                    if (currentSection.includes('likely') || currentSection.includes('outcome') || currentSection.includes('estimate') || currentSection.includes('forecast')) {
                        scenario = scenario ? `${scenario} ${t}` : t;
                    }
                    else if (currentSection.includes('usd') || currentSection.includes('dollar') || currentSection.includes('impact') || currentSection.includes('mean')) {
                        usdImpact = usdImpact ? `${usdImpact} ${t}` : t;
                    }
                    else {
                        otherPoints.push(t);
                    }
                }
            }
            if (scenario || usdImpact) {
                return `
          ${scenario ? `<div style="margin-bottom: 6px; line-height: 1.45;"><strong style="color: var(--text-highlight);">Forecast:</strong> ${escape(scenario)}</div>` : ''}
          ${usdImpact ? `<div style="line-height: 1.45;"><strong style="color: var(--accent-cyan);">USD Impact:</strong> ${escape(usdImpact)}</div>` : ''}
        `;
            }
            // Fallback: render first 2 paragraphs
            const paragraphs = r.blocks.filter((b) => b && b.kind === 'paragraph' && b.text).map((b) => b.text.trim());
            if (paragraphs.length > 0) {
                return `<div style="line-height: 1.45; color: var(--text-main);">${escape(paragraphs.slice(0, 2).join(' '))}</div>`;
            }
        }
        const fallback = r.summary || r.text || '';
        if (fallback)
            return escape(fallback);
        return 'Analysis completed.';
    }
    function extractActualValue(r) {
        if (!r)
            return '';
        const numericValue = (value) => {
            const token = value.trim().replace(/^[*`"']+/, '').match(/^([+-]?\$?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|[KkMmBbTt])?)(?=\s|$|[.,;(])/);
            return token ? token[1].trim() : '';
        };
        if (typeof r.actualValue === 'string') {
            const value = numericValue(r.actualValue);
            if (value)
                return value;
        }
        if (Array.isArray(r.blocks)) {
            for (const b of r.blocks) {
                if (b && b.kind === 'paragraph' && b.text) {
                    const m = b.text.match(/(?:Official Actual Value|Actual Released Value|Actual Value|Actual Result)[*]*\s*:\s*([^\n]+)/i);
                    if (m && m[1]) {
                        const value = numericValue(m[1]);
                        if (value)
                            return value;
                    }
                }
            }
        }
        return '';
    }
    function extractPredictionOutcome(r) {
        if (!r)
            return '';
        if (r.predictionOutcome && typeof r.predictionOutcome === 'string')
            return r.predictionOutcome.trim();
        if (Array.isArray(r.blocks)) {
            for (const b of r.blocks) {
                if (b && b.kind === 'paragraph' && b.text) {
                    const m = b.text.match(/(?:Prediction Outcome|Outcome)\s*:\s*([^\n*]+)/i);
                    if (m && m[1])
                        return m[1].trim().slice(0, 100);
                }
            }
        }
        return '';
    }
    function predictionOutcomeTone(outcome) {
        const verdict = outcome.trim().replace(/^[\s*`"'\[\]-]+/, '').toLowerCase();
        // Read the verdict, not later references to a missed consensus or another forecast.
        if (/^(?:partially|partly|mostly|mixed|directionally|close|insufficient|unknown|unverified|pending)\b/.test(verdict)
            || /^(?:accurate|correct|right|matched)\s+(?:but|only|directionally|in direction)\b/.test(verdict))
            return 'unclear';
        if (/^(?:inaccurate|incorrect|wrong|missed|failed|not (?:accurate|correct|right|matched)|did not match|didn't match)\b/.test(verdict))
            return 'incorrect';
        if (/^(?:accurate|correct|right|matched|exact match|exactly matched|on target|successful)\b/.test(verdict))
            return 'correct';
        return 'unclear';
    }
    function extractWhyWrong(r) {
        if (!r)
            return '';
        if (r.whyWrong && typeof r.whyWrong === 'string')
            return r.whyWrong.trim();
        if (Array.isArray(r.blocks)) {
            for (let i = 0; i < r.blocks.length; i++) {
                const b = r.blocks[i];
                if (b && b.kind === 'heading' && /why.*wrong|post-mortem/i.test(b.text || '')) {
                    const paras = [];
                    for (let j = i + 1; j < Math.min(i + 6, r.blocks.length); j++) {
                        const nextB = r.blocks[j];
                        if (nextB && nextB.kind === 'paragraph' && nextB.text) {
                            paras.push(nextB.text.trim());
                        }
                        else if (nextB && nextB.kind === 'heading') {
                            break;
                        }
                    }
                    if (paras.length > 0)
                        return paras.join(' ');
                }
            }
        }
        return '';
    }
    function updateResearchCell(eventId, researchData, highlight = false) {
        const cell = $(`research-cell-${eventId}`);
        const predCell = $(`pred-cell-${eventId}`);
        const goldCell = $(`gold-cell-${eventId}`);
        const statusCell = $(`status-cell-${eventId}`);
        const r = (researchData && researchData.research) ? researchData.research : researchData;
        if (!r)
            return;
        if (!r.blocks && !r.prediction && !r.summary && !r.text && !r.predictedValue && !r.goldDirection && !r.actualValue && typeof r !== 'string')
            return;
        // Cache the research
        eventResearchCache.set(eventId, researchData);
        const predValue = extractPredictedValue(r);
        const goldDir = extractGoldDirection(r);
        const actualVal = extractActualValue(r);
        const isPostRelease = !!(r.isPostRelease || actualVal);
        if (statusCell) {
            const event = calendarData?.events?.find(ev => ev.id === eventId);
            const released = event?.timeKnown
                ? Date.parse(event.date) <= Date.now()
                : !!event?.dateET && event.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date());
            const outcome = extractPredictionOutcome(r);
            const tone = isPostRelease && released ? predictionOutcomeTone(outcome) : 'unclear';
            statusCell.innerHTML = tone === 'unclear' ? ''
                : `<span class="cal-status-badge ${tone === 'correct' ? 'is-right' : 'is-wrong'}">${tone === 'correct' ? 'Right' : 'Wrong'}</span>`;
            statusCell.title = tone === 'unclear' ? 'Awaiting a clear post-release AI prediction outcome.' : `AI prediction outcome: ${outcome}`;
        }
        // 1. Update AI Prediction exact value column
        if (predCell) {
            if (actualVal) {
                predCell.innerHTML = `
          <div class="cal-pred-combo">
            <div class="ai-pred-badge">
              <i data-lucide="sparkles" style="width: 10px; height: 10px;"></i>
              <span>${escape(predValue || '—')}</span>
            </div>
            <div class="cal-act-badge" title="Research-reported actual; verify against the source. Calendar actuals appear in the Actual column.">
              <span class="cal-act-label">Research</span>
              <span class="cal-act-value">${escape(actualVal)}</span>
            </div>
            <small class="cal-actual-pending">Research-reported actual</small>
          </div>
        `;
                if (typeof lucide !== 'undefined') {
                    try {
                        lucide.createIcons({ root: predCell });
                    }
                    catch (e) { }
                }
            }
            else if (predValue) {
                const isHawkish = /hawkish/i.test(predValue);
                const isDovish = /dovish/i.test(predValue);
                const toneClass = isHawkish ? 'tone-hawkish' : isDovish ? 'tone-dovish' : '';
                predCell.innerHTML = `
          <div class="ai-pred-badge ${toneClass}">
            <i data-lucide="sparkles" style="width: 11px; height: 11px;"></i>
            <span>${escape(predValue)}</span>
          </div>
        `;
                if (typeof lucide !== 'undefined') {
                    try {
                        lucide.createIcons({ root: predCell });
                    }
                    catch (e) { }
                }
            }
            else {
                predCell.innerHTML = '<span class="cal-empty-dash">—</span>';
            }
        }
        if (predCell && isPostRelease && !actualVal) {
            predCell.insertAdjacentHTML('beforeend', '<small class="cal-actual-pending">Research actual: unavailable</small>');
        }
        // 2. Update Gold (XAU) Direction column
        if (goldCell) {
            if (goldDir) {
                const isBullish = /bullish|up/i.test(goldDir);
                const isBearish = /bearish|down/i.test(goldDir);
                const goldClass = isBullish ? 'bullish' : isBearish ? 'bearish' : 'neutral';
                const iconName = isBullish ? 'trending-up' : isBearish ? 'trending-down' : 'minus';
                goldCell.innerHTML = `
          <span class="gold-badge ${goldClass}">
            <i data-lucide="${iconName}" style="width: 12px; height: 12px;"></i>
            <span>${escape(goldDir)}</span>
          </span>
        `;
                if (typeof lucide !== 'undefined') {
                    try {
                        lucide.createIcons({ root: goldCell });
                    }
                    catch (e) { }
                }
            }
            else {
                goldCell.innerHTML = '<span class="cal-empty-dash">—</span>';
            }
        }
        if (predCell && r.groundingStatus !== 'grounded')
            predCell.insertAdjacentHTML('beforeend', '<small style="display:block;color:var(--text-muted)">Unverified analysis</small>');
        // 3. Update Action button column
        if (cell) {
            if (isPostRelease) {
                cell.innerHTML = `
          <button class="cal-action-btn cal-action-postmortem" onclick="window.viewEventAnalysis('${eventId}')" title="View post-mortem on why prediction succeeded or failed">
            <i data-lucide="alert-triangle"></i>
            <span>Post-Mortem</span>
          </button>
        `;
            }
            else {
                cell.innerHTML = `
          <button class="cal-action-btn cal-action-view" onclick="window.viewEventAnalysis('${eventId}')" title="View Intelligent Engine analysis details">
            <i data-lucide="file-text"></i>
            <span>View Details</span>
          </button>
        `;
            }
            if (typeof lucide !== 'undefined') {
                try {
                    lucide.createIcons({ root: cell });
                }
                catch (e) { }
            }
        }
    }
    window.runPostMortem = async function (eventId) {
        closeAnalysisModal();
        await window.analyzeEvent(eventId);
        setTimeout(() => openAnalysisModal(eventId), 400);
    };
    function hasSavedEventResearch(data) {
        const r = data && Object.prototype.hasOwnProperty.call(data, 'research') ? data.research : data;
        if (typeof r === 'string')
            return !!r.trim();
        return !!(r && !r.error && ((Array.isArray(r.blocks) && r.blocks.length) || r.prediction || r.summary || r.text
            || r.predictedValue || r.goldDirection || r.actualValue));
    }
    async function getSavedEventResearch(eventId) {
        if (window.electronAPI) {
            return window.electronAPI.getEventResearch ? window.electronAPI.getEventResearch(eventId) : null;
        }
        const response = await fetch(`/api/event-research?eventId=${encodeURIComponent(eventId)}`);
        if (!response.ok)
            throw new Error('Saved analysis could not be loaded.');
        return response.json();
    }
    function updateAnalysisExportButtons() {
        const ready = !!activeAnalysisEventId && activeAnalysisHasResearch;
        const busy = !!exportingAnalysisFormat;
        for (const [format, id, label] of [
            ['xlsx', 'modal-export-excel-btn', 'Export Excel'],
            ['pdf', 'modal-export-pdf-btn', 'Export PDF']
        ]) {
            const button = $(id);
            if (!button)
                continue;
            button.disabled = !ready || busy;
            button.title = ready ? 'Export this saved analysis' : 'Run an analysis before exporting';
            button.setAttribute('aria-busy', exportingAnalysisFormat === format ? 'true' : 'false');
            button.innerHTML = `<i data-lucide="${exportingAnalysisFormat === format ? 'loader-circle' : format === 'xlsx' ? 'file-spreadsheet' : 'file-text'}"${exportingAnalysisFormat === format ? ' class="spin"' : ''}></i> ${exportingAnalysisFormat === format ? 'Exporting…' : label}`;
        }
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons({ root: $('analysis-detail-modal') });
            }
            catch { }
        }
    }
    function analysisExportFilename(disposition, eventId, format) {
        let filename = '';
        const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i);
        const plain = disposition.match(/filename=(?:"([^"]+)"|([^;]+))/i);
        try {
            filename = encoded ? decodeURIComponent(encoded[1]) : plain ? (plain[1] || plain[2]).trim() : '';
        }
        catch { }
        filename = filename.replace(/[\\/\x00-\x1f\x7f]/g, '_').replace(/^\.+/, '').trim().slice(0, 180);
        return filename && filename.toLowerCase().endsWith(`.${format}`) ? filename : `economic-analysis-${eventId}.${format}`;
    }
    async function exportAnalysis(format) {
        // Capture the selected event before asynchronous work, even if the modal changes.
        const eventId = activeAnalysisEventId;
        if (!eventId || !activeAnalysisHasResearch || exportingAnalysisFormat)
            return;
        exportingAnalysisFormat = format;
        updateAnalysisExportButtons();
        try {
            if (window.electronAPI) {
                if (!window.electronAPI.exportEventAnalysis)
                    throw new Error('Restart the terminal to enable analysis exports.');
                const result = await window.electronAPI.exportEventAnalysis(eventId, format);
                if (result?.canceled)
                    return;
                if (result?.error || !result?.success)
                    throw new Error(result?.error || 'The analysis could not be exported.');
                showToast(`Saved ${result.filename || `analysis.${format}`}`, 'success', 'Analysis exported');
            }
            else {
                if (!service.csrf) {
                    const statusResponse = await fetch('/api/status');
                    if (!statusResponse.ok)
                        throw new Error('The local server is unavailable.');
                    service.csrf = (await statusResponse.json()).csrf || '';
                }
                const response = await fetch('/api/event-analysis/export', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-Macro-Token': service.csrf },
                    body: JSON.stringify({ eventId, format })
                });
                if (!response.ok) {
                    const error = await response.json().catch(() => null);
                    throw new Error(error?.error || 'The analysis could not be exported.');
                }
                const filename = analysisExportFilename(response.headers.get('Content-Disposition') || '', eventId, format);
                const url = URL.createObjectURL(await response.blob());
                const link = document.createElement('a');
                try {
                    link.href = url;
                    link.download = filename;
                    document.body.appendChild(link);
                    link.click();
                }
                finally {
                    link.remove();
                    setTimeout(() => URL.revokeObjectURL(url), 60000);
                }
                showToast(`Download started: ${filename}`, 'success', 'Analysis exported');
            }
        }
        catch (error) {
            showToast(error.message || 'The analysis could not be exported.', 'error', 'Export failed');
        }
        finally {
            exportingAnalysisFormat = null;
            updateAnalysisExportButtons();
        }
    }
    function formatAnalysisParagraph(text, citationsHtml = '') {
        const inline = (value) => escape(sanitizeEngineText(value)).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
        const parts = [];
        for (const paragraph of String(text || '').replace(/\r\n?/g, '\n').split(/\n\s*\n/)) {
            const value = paragraph.trim();
            if (!value)
                continue;
            const numbered = Array.from(value.matchAll(/(?:^|\s)(\d{1,2})[.)]\s+(?=[A-Za-z*])/g));
            if (numbered.length > 1 && numbered.every((match, index) => Number(match[1]) === index + 1)) {
                const intro = value.slice(0, numbered[0].index).trim();
                if (intro)
                    parts.push({ kind: 'paragraph', text: intro });
                parts.push({
                    kind: 'ordered',
                    items: numbered.map((match, index) => value.slice(match.index + match[0].length, numbered[index + 1]?.index ?? value.length).trim())
                });
            }
            else {
                const lines = value.split('\n').map(line => line.trim()).filter(Boolean);
                if (lines.length > 1 && lines.every(line => /^[•*-]\s+/.test(line))) {
                    parts.push({ kind: 'unordered', items: lines.map(line => line.replace(/^[•*-]\s+/, '')) });
                }
                else {
                    parts.push({ kind: 'paragraph', text: value });
                }
            }
        }
        return parts.map((part, index) => {
            const references = index === parts.length - 1 ? citationsHtml : '';
            if (part.kind === 'paragraph')
                return `<p class="analysis-paragraph">${inline(part.text || '')}${references}</p>`;
            const tag = part.kind === 'ordered' ? 'ol' : 'ul';
            return `<${tag} class="analysis-text-list">${part.items.map((item, itemIndex) => `<li>${inline(item)}${itemIndex === part.items.length - 1 ? references : ''}</li>`).join('')}</${tag}>`;
        }).join('');
    }
    async function openAnalysisModal(eventId) {
        const modal = $('analysis-detail-modal');
        if (!modal)
            return;
        const request = ++analysisModalRequest;
        activeAnalysisEventId = eventId;
        activeAnalysisHasResearch = false;
        updateAnalysisExportButtons();
        let ev = null;
        if (calendarData && Array.isArray(calendarData.events)) {
            ev = calendarData.events.find((e) => e.id === eventId);
        }
        const isPast = ev ? (ev.timeKnown ? (new Date(ev.date).getTime() <= Date.now()) : (ev.dateET ? ev.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()) : false)) : false;
        let rData = eventResearchCache.get(eventId);
        if (!rData) {
            try {
                rData = await getSavedEventResearch(eventId);
                if (hasSavedEventResearch(rData))
                    eventResearchCache.set(eventId, rData);
            }
            catch (e) { }
        }
        if (request !== analysisModalRequest || activeAnalysisEventId !== eventId)
            return;
        activeAnalysisHasResearch = hasSavedEventResearch(rData);
        updateAnalysisExportButtons();
        const r = activeAnalysisHasResearch ? ((rData && rData.research) ? rData.research : rData) : null;
        const predValue = r ? extractPredictedValue(r) : '';
        const goldDir = r ? extractGoldDirection(r) : '';
        const actualVal = extractActualValue(r);
        const outcome = extractPredictionOutcome(r);
        const outcomeTone = predictionOutcomeTone(outcome);
        const outcomeIcon = outcomeTone === 'correct' ? 'check-circle' : outcomeTone === 'incorrect' ? 'x-circle' : 'help-circle';
        const outcomeHeading = outcomeTone === 'correct' ? 'Prediction right' : outcomeTone === 'incorrect' ? 'Prediction wrong' : 'Outcome review';
        const whyWrong = extractWhyWrong(r);
        const isPostRelease = !!(r && (r.isPostRelease || actualVal));
        const isGoldBull = /bullish|up/i.test(goldDir);
        const isGoldBear = /bearish|down/i.test(goldDir);
        const goldIcon = isGoldBull ? 'trending-up' : isGoldBear ? 'trending-down' : 'minus';
        const titleEl = $('modal-event-title');
        const metaEl = $('modal-event-meta');
        if (titleEl)
            titleEl.textContent = ev ? ev.title : 'Economic Event Analysis';
        if (metaEl) {
            const dateStr = ev ? (ev.date ? new Date(ev.date).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : ev.dateET) : '';
            metaEl.textContent = `${ev ? (ev.currency || 'USD') + ' · ' : ''}${dateStr}`;
        }
        const metricsEl = $('modal-metrics-bar');
        if (metricsEl) {
            const impactClass = ev ? (ev.impact === 'High' ? 'impact-badge-high' : ev.impact === 'Medium' ? 'impact-badge-med' : 'impact-badge-low') : 'impact-badge-low';
            if (isPostRelease) {
                metricsEl.className = 'modal-metrics-grid is-post-release';
                metricsEl.innerHTML = `
          <div class="modal-metric-box">
            <div class="metric-label">Impact</div>
            <div class="metric-val"><span class="${impactClass}">${escape(ev ? ev.impact : '—')}</span></div>
          </div>
          <div class="modal-metric-box">
            <div class="metric-label">Previous</div>
            <div class="metric-val text-muted">${escape(ev ? ev.previous || '—' : '—')}</div>
          </div>
          <div class="modal-metric-box">
            <div class="metric-label">Consensus</div>
            <div class="metric-val text-highlight">${escape(ev ? ev.consensus || '—' : '—')}</div>
          </div>
          <div class="modal-metric-box highlight-cyan">
            <div class="metric-label text-cyan">AI forecast</div>
            <div class="metric-val text-cyan">${escape(predValue || '—')}</div>
          </div>
          <div class="modal-metric-box highlight-act">
            <div class="metric-label text-act" title="Calendar actual from the release source">Actual</div>
            <div class="metric-val text-act">${escape(ev?.actual || 'Pending')}</div>
            ${actualVal ? `<small>Research-reported: ${escape(actualVal)} · verify source</small>` : ''}
          </div>
          <div class="modal-metric-box highlight-gold">
            <div class="metric-label text-gold">Gold bias</div>
            <div class="metric-val text-gold">
              <i data-lucide="${goldIcon}"></i>
              <span>${escape(goldDir || 'Neutral')}</span>
            </div>
          </div>
        `;
            }
            else {
                metricsEl.className = 'modal-metrics-grid';
                metricsEl.innerHTML = `
          <div class="modal-metric-box">
            <div class="metric-label">Impact</div>
            <div class="metric-val"><span class="${impactClass}">${escape(ev ? ev.impact : '—')}</span></div>
          </div>
          <div class="modal-metric-box">
            <div class="metric-label">Previous</div>
            <div class="metric-val text-muted">${escape(ev ? ev.previous || '—' : '—')}</div>
          </div>
          <div class="modal-metric-box">
            <div class="metric-label">Consensus</div>
            <div class="metric-val text-highlight">${escape(ev ? ev.consensus || '—' : '—')}</div>
          </div>
          <div class="modal-metric-box highlight-cyan">
            <div class="metric-label text-cyan">AI forecast</div>
            <div class="metric-val text-cyan">
              <i data-lucide="sparkles"></i>
              <span>${escape(predValue || 'Pending')}</span>
            </div>
          </div>
          <div class="modal-metric-box highlight-gold">
            <div class="metric-label text-gold">Gold bias</div>
            <div class="metric-val text-gold">
              <i data-lucide="${goldIcon}"></i>
              <span>${escape(goldDir || 'Neutral')}</span>
            </div>
          </div>
        `;
            }
        }
        const bodyEl = $('modal-analysis-body');
        if (bodyEl) {
            let topHeroBanner = '';
            if (isPostRelease) {
                topHeroBanner = `
          <div class="modal-postmortem-banner" data-outcome="${outcomeTone}">
            <div class="banner-top-row">
              <span class="banner-title">
                <i data-lucide="${outcomeIcon}"></i> ${outcomeHeading}
              </span>
              ${outcomeTone !== 'unclear' ? `<span class="banner-outcome-badge">${outcomeTone === 'correct' ? 'Right' : 'Wrong'}</span>` : ''}
            </div>
            <div class="banner-text">${outcomeTone === 'unclear' ? 'A clear prediction outcome is not available yet.' : 'The post-release analysis marked this AI forecast as ' + (outcomeTone === 'correct' ? 'right.' : 'wrong.')} Review the assessment and supporting evidence below.</div>
          </div>
        `;
            }
            else if (isPast) {
                topHeroBanner = `
          <div class="modal-notice-banner">
            <div>
              <div class="notice-title">
                <i data-lucide="info"></i> Release time has passed
              </div>
              <div class="notice-desc">Review the AI forecast against the release. Actual values update from release sources when a matching result is available.</div>
            </div>
            <button class="cal-action-btn cal-action-postmortem" onclick="window.runPostMortem('${eventId}')">
              <i data-lucide="zap"></i>
              <span>Review outcome</span>
            </button>
          </div>
        `;
            }
            if (r && Array.isArray(r.blocks) && r.blocks.length > 0) {
                const reportText = r.blocks.filter((block) => block?.kind === 'paragraph').map((block) => String(block.text || '')).join(' ').replace(/\s+/g, ' ');
                const includesReportText = (text) => !!text && reportText.includes(text.replace(/\s+/g, ' '));
                let sectionsHtml = topHeroBanner + `<div class="analysis-evidence-note"><i data-lucide="info"></i><p>${escape(r.evidenceWarning || (r.groundingStatus === 'grounded' ? 'Search-grounded references are attached only where the provider returned source support. Other claims remain unverified.' : 'Source support is unavailable. Treat this report as unverified analysis.'))}</p></div>`;
                if (outcome && !includesReportText(outcome)) {
                    sectionsHtml += `<section class="analysis-section-card"><div class="section-title"><i data-lucide="${outcomeIcon}"></i><span>Prediction assessment</span></div>${formatAnalysisParagraph(outcome)}</section>`;
                }
                if (whyWrong && !includesReportText(whyWrong)) {
                    sectionsHtml += `<section class="analysis-section-card"><div class="section-title"><i data-lucide="list-checks"></i><span>What drove the outcome</span></div>${formatAnalysisParagraph(whyWrong)}</section>`;
                }
                let currentSectionTitle = '';
                let currentSectionIcon = 'info';
                let currentParagraphs = [];
                const flushSection = () => {
                    if (currentSectionTitle && currentParagraphs.length > 0) {
                        const isSourceSection = currentSectionTitle.toLowerCase().includes('sources and indicators') || currentSectionTitle.toLowerCase().includes('indicators analyzed');
                        const isMathSection = currentSectionTitle.toLowerCase().includes('quantitative component') || currentSectionTitle.toLowerCase().includes('component build-up') || currentSectionTitle.toLowerCase().includes('mathematical');
                        sectionsHtml += `
              <section class="analysis-section-card${isSourceSection ? ' analysis-source-section' : isMathSection ? ' analysis-math-section' : ''}">
                <div class="section-title">
                  <i data-lucide="${currentSectionIcon}"></i>
                  <span>${escape(sanitizeEngineText(currentSectionTitle))}</span>
                </div>
                ${currentParagraphs.map(p => {
                            const citationIds = Array.isArray(p.citations) ? p.citations.filter(c => Number.isInteger(c) && c > 0) : [];
                            const cits = r.evidenceVersion === 1 && r.groundingStatus === 'grounded' && citationIds.length > 0
                                ? ` <span class="citation-inline-badge">${citationIds.map(c => `[${c}]`).join(' ')}</span>`
                                : '';
                            return formatAnalysisParagraph(p.text, cits);
                        }).join('')}
              </section>
            `;
                    }
                    currentParagraphs = [];
                };
                for (const b of r.blocks) {
                    if (!b)
                        continue;
                    if (b.kind === 'heading') {
                        flushSection();
                        currentSectionTitle = b.text || 'Analysis';
                        const lower = currentSectionTitle.toLowerCase();
                        if (lower.includes('exact') || lower.includes('value vs prediction') || lower.includes('actual released')) {
                            currentSectionIcon = 'check-circle';
                        }
                        else if (lower.includes('quantitative component') || lower.includes('component build-up') || lower.includes('mathematical')) {
                            currentSectionIcon = 'calculator';
                        }
                        else if (lower.includes('why') || lower.includes('wrong') || lower.includes('post-mortem breakdown')) {
                            currentSectionIcon = 'alert-triangle';
                        }
                        else if (lower.includes('sources and indicators') || lower.includes('indicators analyzed')) {
                            currentSectionIcon = 'compass';
                        }
                        else if (lower.includes('likely') || lower.includes('outcome') || lower.includes('forecast')) {
                            currentSectionIcon = 'target';
                        }
                        else if (lower.includes('indicator') || lower.includes('driving')) {
                            currentSectionIcon = 'trending-up';
                        }
                        else if (lower.includes('gold') || lower.includes('xau')) {
                            currentSectionIcon = 'coins';
                        }
                        else if (lower.includes('reaction') || lower.includes('realized')) {
                            currentSectionIcon = 'activity';
                        }
                        else if (lower.includes('takeaway') || lower.includes('adjustment')) {
                            currentSectionIcon = 'sliders';
                        }
                        else if (lower.includes('usd') || lower.includes('mean') || lower.includes('dollar')) {
                            currentSectionIcon = 'dollar-sign';
                        }
                        else if (lower.includes('change') || lower.includes('uncertain') || lower.includes('risk')) {
                            currentSectionIcon = 'alert-triangle';
                        }
                        else {
                            currentSectionIcon = 'file-text';
                        }
                    }
                    else if (b.kind === 'paragraph') {
                        if (!currentSectionTitle)
                            currentSectionTitle = 'Overview';
                        currentParagraphs.push({ text: b.text || '', citations: b.citations });
                    }
                }
                flushSection();
                // If goldDir was extracted or inferred and not yet in a section header, add transmission card
                if (goldDir && !r.blocks.some((block) => block?.kind === 'heading' && /gold|xau/i.test(block.text || ''))) {
                    sectionsHtml += `
            <section class="analysis-section-card">
              <div class="section-title">
                <i data-lucide="coins"></i>
                <span>Gold transmission · XAU/USD</span>
              </div>
              <p class="analysis-paragraph">Based on macroeconomic transmission channels between US yield curves, USD strength, and real interest rate expectations, the event outcome implies a <strong>${escape(goldDir)}</strong> bias for Gold (XAU/USD).</p>
            </section>
          `;
                }
                if (Array.isArray(r.sources) && r.sources.length > 0) {
                    sectionsHtml += `
            <section class="analysis-section-card">
              <div class="section-title">
                <i data-lucide="shield-check"></i>
                <span>Search references · ${r.sources.length}</span>
              </div>
              <div class="analysis-citation-list">
                ${r.sources.filter((s) => s && /^https?:\/\//i.test(s.url)).map((s) => `
                  <a href="${escape(s.url)}" target="_blank" rel="noopener noreferrer" class="analysis-citation-link">
                    <div class="analysis-citation-copy">
                      <span class="citation-agency-badge">[${escape(s.id)}] ${escape(s.agency || 'Search source')}</span>
                      <span class="analysis-citation-title">${escape(s.title || s.url)}</span>
                      <span class="analysis-citation-url">${escape(s.url)}</span>
                    </div>
                    <i data-lucide="external-link"></i>
                  </a>
                `).join('')}
              </div>
            </section>
          `;
                }
                if (Array.isArray(r.backgroundSources) && r.backgroundSources.length) {
                    sectionsHtml += `<section class="analysis-section-card"><div class="section-title"><i data-lucide="book-open"></i><span>Background reading · not verified claim support</span></div><div class="analysis-citation-list">${r.backgroundSources.filter(s => s && /^https:\/\//i.test(s.url)).map(s => `<a class="analysis-citation-link" href="${escape(s.url)}" target="_blank" rel="noopener noreferrer"><span class="analysis-citation-copy"><span class="analysis-citation-title">${escape(s.title || s.url)}</span><span class="analysis-citation-url">${escape(s.url)}</span></span><i data-lucide="external-link"></i></a>`).join('')}</div></section>`;
                }
                bodyEl.innerHTML = sectionsHtml || '<p style="color: var(--text-muted);">No detailed report returned.</p>';
            }
            else if (r) {
                const reportText = typeof r === 'string' ? r : r.prediction || r.summary || r.text || 'Analysis completed.';
                bodyEl.innerHTML = topHeroBanner + `
          ${typeof r !== 'string' ? `<div class="analysis-evidence-note"><i data-lucide="info"></i><p>${escape(r.evidenceWarning || (r.groundingStatus === 'grounded' ? 'Search-grounded references are attached only where the provider returned source support. Other claims remain unverified.' : 'Source support is unavailable. Treat this report as unverified analysis.'))}</p></div>` : ''}
          <section class="analysis-section-card">
            <div class="section-title">
              <i data-lucide="file-text"></i>
              <span>Analysis report</span>
            </div>
            ${formatAnalysisParagraph(reportText)}
          </section>
          ${outcome && !reportText.includes(outcome) ? `<section class="analysis-section-card"><div class="section-title"><i data-lucide="${outcomeIcon}"></i><span>Prediction assessment</span></div>${formatAnalysisParagraph(outcome)}</section>` : ''}
          ${whyWrong && !reportText.includes(whyWrong) ? `<section class="analysis-section-card"><div class="section-title"><i data-lucide="list-checks"></i><span>What drove the outcome</span></div>${formatAnalysisParagraph(whyWrong)}</section>` : ''}
        `;
            }
            else {
                bodyEl.innerHTML = topHeroBanner || '<p style="color: var(--text-muted); text-align: center; padding: 30px;">No research available for this event yet.</p>';
            }
        }
        const modelEl = $('modal-model-name');
        if (modelEl)
            modelEl.textContent = 'AI research';
        const reanalyzeBtn = $('modal-reanalyze-btn');
        if (reanalyzeBtn) {
            reanalyzeBtn.innerHTML = `<i data-lucide="refresh-cw" style="width: 11px; height: 11px;"></i> ${isPast ? 'Re-run Post-Mortem' : 'Re-run Analysis'}`;
            reanalyzeBtn.onclick = async () => {
                closeAnalysisModal();
                await window.analyzeEvent(eventId);
                setTimeout(() => openAnalysisModal(eventId), 400);
            };
        }
        modal.classList.add('open');
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons({ root: modal });
            }
            catch (e) { }
        }
    }
    window.viewEventAnalysis = openAnalysisModal;
    // -------------------------------------------------------------------------
    // EVENT LISTENERS & WIDGET WIRING
    // -------------------------------------------------------------------------
    function setupEventListeners() {
        // What-If Simulator in Trader Cockpit
        const simGrowth = $('sim-growth');
        const simInfl = $('sim-infl');
        const simGrowthVal = $('sim-growth-val');
        const simInflVal = $('sim-infl-val');
        const simReset = $('sim-reset-btn');
        const updateSimulator = () => {
            state.simActive = true;
            state.simGrowth = parseFloat(simGrowth.value);
            state.simInfl = parseFloat(simInfl.value);
            simGrowthVal.textContent = (state.simGrowth >= 0 ? '+' : '') + state.simGrowth.toFixed(1);
            simInflVal.textContent = (state.simInfl >= 0 ? '+' : '') + state.simInfl.toFixed(1);
            renderCockpit();
        };
        if (simGrowth && simInfl) {
            simGrowth.addEventListener('input', updateSimulator);
            simInfl.addEventListener('input', updateSimulator);
        }
        if (simReset) {
            simReset.addEventListener('click', () => {
                state.simActive = false;
                const calc = computeMacroCalculations();
                simGrowth.value = calc.actualGrowthAvg;
                simInfl.value = calc.actualInflAvg;
                simGrowthVal.textContent = (calc.actualGrowthAvg >= 0 ? '+' : '') + calc.actualGrowthAvg.toFixed(1);
                simInflVal.textContent = (calc.actualInflAvg >= 0 ? '+' : '') + calc.actualInflAvg.toFixed(1);
                renderCockpit();
                showToast('Simulator reset to actual observations', 'refresh-cw');
            });
        }
        // Scorecard Search & Group Filters
        $('scorecard-search').addEventListener('input', e => {
            state.scorecardSearch = e.target.value;
            const calc = computeMacroCalculations();
            renderScorecardTable(calc);
        });
        document.querySelectorAll('.scorecard-filter-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('.scorecard-filter-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                state.scorecardGroup = btn.dataset.grp;
                const calc = computeMacroCalculations();
                renderScorecardTable(calc);
            });
        });
        // Playbook Regime Switcher
        document.querySelectorAll('.regime-switch-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('.regime-switch-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                state.playbookRegime = btn.dataset.regime;
                const calc = computeMacroCalculations();
                renderPlaybooks(state.playbookRegime === 'actual' ? calc.regimeId : state.playbookRegime);
            });
        });
        // Gold policy-rate scenario slider
        const exoSlider = $('exo-spread-slider');
        const exoVal = $('exo-spread-val');
        const exoReset = $('exo-reset-btn');
        if (exoSlider && exoVal) {
            exoSlider.addEventListener('input', () => {
                state.exoSpreadShift = parseInt(exoSlider.value);
                exoVal.textContent = `${state.exoSpreadShift >= 0 ? '+' : ''}${state.exoSpreadShift} bps`;
                renderExogenous();
            });
        }
        if (exoReset) {
            exoReset.addEventListener('click', () => {
                state.exoSpreadShift = 0;
                exoSlider.value = 0;
                exoVal.textContent = '0 bps';
                renderExogenous();
                showToast('Policy-rate scenario reset', 'refresh-cw');
            });
        }
        // Observatory Filters & Search
        $('filters').innerHTML = ['All indicators', ...groups].map(g => `<button class="filter-btn ${g === state.group ? 'active' : ''}" data-group="${g}">${g}</button>`).join('');
        $('filters').addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b)
                return;
            state.group = b.dataset.group;
            document.querySelectorAll('#filters .filter-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.group === state.group));
            renderRows();
        });
        $('observatory-search').addEventListener('input', e => {
            state.obsSearch = e.target.value;
            renderRows();
        });
        // Observatory Column Sorting
        const setSort = col => {
            if (state.obsSortCol === col)
                state.obsSortAsc = !state.obsSortAsc;
            else {
                state.obsSortCol = col;
                state.obsSortAsc = true;
            }
            renderRows();
        };
        $('th-name').addEventListener('click', () => setSort('name'));
        $('th-val').addEventListener('click', () => setSort('val'));
        $('th-rank').addEventListener('click', () => setSort('rank'));
        // Range buttons in Detail Sidebar
        $('ranges').addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b)
                return;
            state.years = b.dataset.years;
            document.querySelectorAll('#ranges button').forEach(btn => btn.classList.toggle('active', btn.dataset.years === state.years));
            renderDetail();
        });
        // Economic Calendar Filters
        document.querySelectorAll('#cal-period-filters button').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('#cal-period-filters button').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                state.calPeriod = btn.dataset.period;
                renderCalendar();
            });
        });
        const impactSelect = $('cal-impact-select');
        if (impactSelect) {
            impactSelect.addEventListener('change', () => {
                state.calImpact = impactSelect.value;
                renderCalendar();
            });
        }
        const upcomingToggle = $('cal-upcoming-only');
        const releasedToggle = $('cal-released-only');
        if (upcomingToggle) {
            upcomingToggle.addEventListener('change', () => {
                state.calUpcomingOnly = upcomingToggle.checked;
                if (upcomingToggle.checked) {
                    state.calReleasedOnly = false;
                    if (releasedToggle)
                        releasedToggle.checked = false;
                }
                renderCalendar();
            });
        }
        if (releasedToggle) {
            releasedToggle.addEventListener('change', () => {
                state.calReleasedOnly = releasedToggle.checked;
                if (releasedToggle.checked) {
                    state.calUpcomingOnly = false;
                    if (upcomingToggle)
                        upcomingToggle.checked = false;
                }
                renderCalendar();
            });
        }
        $('calendar-search').addEventListener('input', e => {
            state.calSearch = e.target.value;
            renderCalendar();
        });
        $('refresh-workspace').addEventListener('click', renderWorkspace);
        $('ta-journal').addEventListener('click', () => { pendingJournalSnapshot = terminalInsights.technical?.snapshotId || ''; switchView('workspace'); });
        $('refresh-analytics').addEventListener('click', renderAnalytics);
        $('refresh-calendar').addEventListener('click', async () => {
            const button = $('refresh-calendar');
            button.disabled = true;
            $('cal-refresh-icon')?.classList.add('spin');
            try {
                const refreshed = await renderCalendar(true);
                if (!refreshed)
                    throw new Error(calendarRefreshError || calendarData?.error || 'Calendar refresh failed.');
                showToast(calendarData.stale || calendarData.actualsWarning ? 'Calendar checked. Some source data is delayed or unavailable; see the source status.' : 'Calendar checked for available release values.', 'info', 'Economic calendar');
            }
            catch (err) {
                showToast(err.message, 'error', 'Economic calendar');
            }
            finally {
                button.disabled = false;
                $('cal-refresh-icon')?.classList.remove('spin');
            }
        });
        // CSV Export (if present)
        if ($('export')) {
            $('export').addEventListener('click', () => {
                const rows = [['Category', 'Indicator', 'Latest Value', 'Unit', 'Change', 'Historical Percentile', 'Cutoff Date']];
                DATA.series.forEach(s => {
                    const r = summary(s);
                    rows.push([s.group, s.name, r.last ? r.last[1] : '', s.unit, r.delta ?? '', r.percentile ? number(r.percentile, 1) : '', state.cutoff]);
                });
                const csv = rows.map(r => r.map(v => `"${String(v).replaceAll('"', '""')}"`).join(',')).join('\r\n');
                const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `quantra-macro-${state.cutoff}.csv`;
                a.click();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
                showToast(`Exported ${DATA.series.length} indicators to CSV`, 'download');
            });
        }
        // Refresh FRED Data
        $('refresh').addEventListener('click', async () => {
            $('refresh').disabled = true;
            $('refresh-icon').classList.add('spin');
            showToast('Downloading latest observations from FRED...', 'refresh-cw');
            try {
                if (window.electronAPI) {
                    const res = await window.electronAPI.refreshFred();
                    if (res.success) {
                        showToast('FRED series updated successfully', 'success', 'FRED Sync Complete');
                        setTimeout(() => location.reload(), 600);
                    }
                    else {
                        throw new Error(res.error || 'Refresh failed');
                    }
                }
                else {
                    const res = await fetch('/api/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Macro-Token': service.csrf } });
                    if (!res.ok)
                        throw new Error('Web refresh failed');
                    showToast('Data refreshed', 'success', 'Data Sync Complete');
                    setTimeout(() => location.reload(), 600);
                }
            }
            catch (err) {
                showToast(`Refresh error: ${err.message}`, 'error', 'FRED Sync Error');
            }
            finally {
                $('refresh').disabled = false;
                $('refresh-icon').classList.remove('spin');
            }
        });
        // Generate Intelligent Engine Forecasts
        $('predict').addEventListener('click', async () => {
            $('predict').disabled = true;
            $('predict-icon').classList.add('spin');
            showToast('Intelligent Engine generating forward nowcasts...', 'info', 'Intelligent Engine');
            try {
                if (window.electronAPI) {
                    const res = await window.electronAPI.generateForecast();
                    if (res.success && res.forecast) {
                        showForecast(res.forecast);
                        showToast('Predictions generated', 'success', 'Intelligent Engine');
                    }
                    else {
                        throw new Error(res.error || 'Forecast generation failed.');
                    }
                }
                else {
                    const res = await fetch('/api/forecast', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Macro-Token': service.csrf } });
                    const data = await res.json();
                    if (data.forecast) {
                        showForecast(data.forecast);
                        showToast('Predictions generated', 'success', 'Intelligent Engine');
                    }
                    else {
                        throw new Error(data.error || 'Forecast failed.');
                    }
                }
            }
            catch (err) {
                showToast(err.message, 'error', 'Intelligent Engine Error');
            }
            finally {
                $('predict').disabled = false;
                $('predict-icon').classList.remove('spin');
            }
        });
    }
    // -------------------------------------------------------------------------
    // GLOBAL ERROR HANDLERS (Toastify Alert Capture)
    // -------------------------------------------------------------------------
    window.addEventListener('error', (event) => {
        showToast(event.message || 'An unexpected runtime error occurred', 'error', 'System Runtime Error');
    });
    window.addEventListener('unhandledrejection', (event) => {
        const reason = event.reason?.message || (typeof event.reason === 'string' ? event.reason : 'Async operation rejected');
        showToast(reason, 'error', 'Promise Rejection');
    });
    function initTechnicalAnalysis() {
        let candles = [];
        let analysis = null;
        let busy = false;
        let revision = 0;
        let live = true;
        let fetching = false;
        let timer = null;
        let closedCandles = [];
        let feedStale = false;
        let visibleCandles = 180;
        let candleOffset = 0;
        let priceOffset = 0;
        let drag = null;
        const chart = $('ta-chart');
        function resetChart() {
            visibleCandles = 180;
            candleOffset = 0;
            priceOffset = 0;
            draw();
        }
        function zoomChart(factor) {
            visibleCandles = Math.max(20, Math.min(Math.max(20, candles.length), Math.round(visibleCandles * factor)));
            draw();
        }
        $('ta-zoom-in').addEventListener('click', () => zoomChart(0.8));
        $('ta-zoom-out').addEventListener('click', () => zoomChart(1.25));
        $('ta-reset-chart').addEventListener('click', resetChart);
        chart.addEventListener('pointerdown', event => {
            if (!candles.length || event.button !== 0)
                return;
            const svg = chart.querySelector('svg');
            if (!svg)
                return;
            const bounds = svg.getBoundingClientRect();
            drag = { id: event.pointerId, x: event.clientX, y: event.clientY, offset: candleOffset, price: priceOffset, width: bounds.width, height: bounds.height };
            chart.setPointerCapture(event.pointerId);
            chart.classList.add('is-dragging');
            event.preventDefault();
        });
        chart.addEventListener('pointermove', event => {
            if (!drag || event.pointerId !== drag.id)
                return;
            candleOffset = Math.max(0, Math.min(Math.max(0, candles.length - visibleCandles), drag.offset + Math.round((event.clientX - drag.x) / (drag.width * 975 / 1100) * Math.min(visibleCandles, candles.length))));
            priceOffset = drag.price + (event.clientY - drag.y) / (drag.height * 366 / 440);
            draw();
        });
        function endDrag(event) {
            if (!drag || event.pointerId !== drag.id)
                return;
            drag = null;
            chart.classList.remove('is-dragging');
            if (chart.hasPointerCapture(event.pointerId))
                chart.releasePointerCapture(event.pointerId);
        }
        chart.addEventListener('pointerup', endDrag);
        chart.addEventListener('pointercancel', endDrag);
        chart.addEventListener('lostpointercapture', endDrag);
        chart.addEventListener('wheel', event => {
            if (!candles.length)
                return;
            event.preventDefault();
            zoomChart(event.deltaY < 0 ? 0.8 : 1.25);
        }, { passive: false });
        chart.addEventListener('keydown', event => {
            if (!candles.length)
                return;
            if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
                candleOffset += (event.key === 'ArrowLeft' ? 1 : -1) * Math.max(1, Math.round(visibleCandles / 10));
                draw();
            }
            else if (event.key === '+' || event.key === '=')
                zoomChart(0.8);
            else if (event.key === '-')
                zoomChart(1.25);
            else if (event.key === 'Home')
                resetChart();
            else
                return;
            event.preventDefault();
        });
        async function requestTechnical(path, payload, desktopMethod) {
            if (window.electronAPI?.[desktopMethod])
                return window.electronAPI[desktopMethod](path === '/api/gold-market-data' ? payload.timeframe : payload);
            const status = await (await fetch('/api/status')).json();
            return (await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Macro-Token': status.csrf }, body: JSON.stringify(payload) })).json();
        }
        async function refreshGold() {
            if (!live || fetching)
                return;
            fetching = true;
            const requestedRevision = revision;
            try {
                const result = await requestTechnical('/api/gold-market-data', { timeframe: $('ta-timeframe').value }, 'getGoldMarketData');
                if (!live || requestedRevision !== revision)
                    return;
                if (result.error)
                    throw new Error(result.error);
                const market = result.market;
                terminalInsights.gold = market;
                if (state.view === 'exogenous')
                    renderExogenous();
                feedStale = market.stale;
                candles = market.candles;
                closedCandles = market.closedCandles;
                draw();
                $('ta-analyze').disabled = busy || market.stale;
                $('ta-feed-badge').textContent = market.stale ? 'Stale' : 'Connected';
                $('ta-feed-badge').dataset.state = market.stale ? 'stale' : 'live';
                $('ta-feed-status').textContent = `Latest candle ${new Date(market.asOf).toLocaleString()} · refreshes every minute`;
                $('ta-feed-status').title = `${market.provider}. ${market.note || ''} Checked ${market.fetchedAt}`;
                renderDailyBriefing();
                if (!analysis && !busy)
                    $('ta-status').textContent = market.stale ? 'Waiting for fresh candles. The market may be closed.' : 'Ready to analyze market structure and POI zones.';
            }
            catch (err) {
                if (live && requestedRevision === revision) {
                    feedStale = true;
                    if (terminalInsights.gold)
                        terminalInsights.gold.stale = true;
                    if (state.view === 'exogenous')
                        renderExogenous();
                    renderDailyBriefing();
                    $('ta-analyze').disabled = true;
                    $('ta-feed-badge').textContent = 'Unavailable';
                    $('ta-feed-badge').dataset.state = 'stale';
                    $('ta-feed-status').textContent = `Feed unavailable: ${err.message} Retrying automatically in one minute. Last received candles are retained.`;
                }
            }
            finally {
                fetching = false;
                if (live)
                    timer = setTimeout(refreshGold, requestedRevision !== revision ? 0 : 60000);
            }
        }
        function draw() {
            if (!candles.length)
                return;
            candleOffset = Math.max(0, Math.min(candleOffset, Math.max(0, candles.length - visibleCandles)));
            const end = candles.length - candleOffset;
            const shown = candles.slice(Math.max(0, end - visibleCandles), end);
            const zones = analysis?.zones || [];
            const width = 1100, height = 440, left = 20, right = 105, top = 32, bottom = 42;
            const low = Math.min(...shown.map(c => c.low), ...zones.map(z => z.low));
            const high = Math.max(...shown.map(c => c.high), ...zones.map(z => z.high));
            const pad = Math.max((high - low) * 0.08, 1);
            const shift = priceOffset * (high - low + pad * 2);
            const y = value => top + (high + pad + shift - value) / (high - low + pad * 2) * (height - top - bottom);
            const step = (width - left - right) / shown.length;
            let svg = '<defs><clipPath id="ta-plot-clip"><rect x="20" y="32" width="975" height="366"/></clipPath></defs>';
            for (let i = 0; i <= 5; i++) {
                const price = low - pad + shift + (high - low + pad * 2) * i / 5;
                svg += `<line x1="${left}" x2="${width - right}" y1="${y(price)}" y2="${y(price)}" stroke="var(--border)"/><text x="${width - right + 8}" y="${y(price) + 4}" fill="var(--text-muted)" font-size="11">${number(price)}</text>`;
            }
            svg += '<g clip-path="url(#ta-plot-clip)">';
            for (const [i, z] of zones.entries()) {
                const color = ['support', 'demand'].includes(z.type) ? 'var(--bullish)' : ['resistance', 'supply'].includes(z.type) ? 'var(--bearish)' : 'var(--accent-cyan)';
                svg += `<g><title>${escape(z.label)}: ${number(z.low)}–${number(z.high)}. ${escape(z.reason)}</title><rect x="${left}" y="${y(z.high)}" width="${width - left - right}" height="${Math.max(2, y(z.low) - y(z.high))}" fill="${color}" fill-opacity="0.12" stroke="${color}" stroke-dasharray="4 3"/><text x="${left + 6}" y="${top + 12 + i * 15}" fill="${color}" font-size="11">${i + 1}. ${escape(z.label)} · ${number(z.low)}–${number(z.high)}</text></g>`;
            }
            shown.forEach((c, i) => {
                const x = left + step * (i + 0.5), color = c.close >= c.open ? 'var(--bullish)' : 'var(--bearish)';
                svg += `<g><title>${escape(c.time)} · O ${c.open} H ${c.high} L ${c.low} C ${c.close}</title><line x1="${x}" x2="${x}" y1="${y(c.high)}" y2="${y(c.low)}" stroke="${color}"/><rect x="${x - step * 0.3}" y="${y(Math.max(c.open, c.close))}" width="${Math.max(1, step * 0.6)}" height="${Math.max(1, Math.abs(y(c.open) - y(c.close)))}" fill="${color}"/></g>`;
            });
            svg += `</g><text x="${left}" y="${height - 12}" fill="var(--text-muted)" font-size="11">${escape(shown[0].time)} UTC</text><text x="${width - right}" y="${height - 12}" text-anchor="end" fill="var(--text-muted)" font-size="11">${escape(shown[shown.length - 1].time)} · USD / oz</text>`;
            $('ta-chart').innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Gold candles with AI points of interest">${svg}</svg>`;
        }
        function clearAnalysis() {
            revision++;
            analysis = null;
            terminalInsights.technical = null;
            $('ta-journal').disabled = true;
            $('ta-analysis').innerHTML = '<div class="ta-insights-empty">Structure, bias, and POI zones will appear after analysis.</div>';
            draw();
        }
        $('ta-timeframe').addEventListener('change', () => {
            clearAnalysis();
            resetChart();
            clearTimeout(timer);
            candles = [];
            closedCandles = [];
            feedStale = true;
            $('ta-analyze').disabled = true;
            $('ta-chart').innerHTML = '<div class="ta-empty">Loading the selected timeframe…</div>';
            $('ta-feed-badge').textContent = 'Connecting';
            $('ta-feed-badge').dataset.state = 'offline';
            $('ta-feed-status').textContent = 'Loading gold candles…';
            $('ta-status').textContent = 'Waiting for market data…';
            terminalInsights.gold = null;
            renderDailyBriefing();
            refreshGold();
        });
        $('ta-analyze').addEventListener('click', async () => {
            if (busy || !live || !candles.length || feedStale)
                return;
            busy = true;
            const currentRevision = revision;
            const button = $('ta-analyze');
            button.disabled = true;
            button.textContent = 'Analyzing gold…';
            $('ta-status').textContent = 'Finding market structure and points of interest…';
            try {
                const payload = { candles: closedCandles, timeframe: $('ta-timeframe').value };
                let result;
                if (window.electronAPI?.analyzeTechnical)
                    result = await window.electronAPI.analyzeTechnical(payload);
                else {
                    const status = await (await fetch('/api/status')).json();
                    result = await (await fetch('/api/technical-analysis', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Macro-Token': status.csrf }, body: JSON.stringify(payload) })).json();
                }
                if (result.error)
                    throw new Error(result.error);
                if (revision !== currentRevision)
                    return;
                analysis = result.analysis;
                terminalInsights.technical = analysis;
                $('ta-journal').disabled = !analysis.snapshotId;
                renderDailyBriefing();
                draw();
                $('ta-status').textContent = `${analysis.bias.toUpperCase()} · ${analysis.timeframe} · ${analysis.zones.length} POI zones`;
                const contextHtml = `<p class="ta-muted">Calculated structure: ${escape(analysis.structure.bias)} · ATR(14): ${number(analysis.structure.atr14)} · ${analysis.structure.gapCount} candle gaps</p><p class="ta-muted">${analysis.higherTimeframes.map(context => context.unavailable ? `${escape(context.timeframe)}: unavailable — ${escape(context.unavailable)}` : `${escape(context.timeframe)}: ${escape(context.bias)} (through ${escape(context.asOf)})`).join('<br>')}</p>`;
                $('ta-analysis').innerHTML = `<p>${escape(analysis.summary)}</p>${contextHtml}<div class="ta-zones">${analysis.zones.map((z, i) => `<article class="ta-zone"><h3>${i + 1}. ${escape(z.label)}</h3><p>${escape(z.type.replace(/_/g, ' '))} · ${number(z.low)}–${number(z.high)}<br>${escape(z.invalidationRule)} · Confidence: ${escape(z.confidence)}</p><p>${escape(z.reason)}</p><p class="ta-muted">Created: ${escape(z.createdAt)}<br>Confirmed: ${escape(z.confirmedAt)} · Later touches: ${z.touches}<br>Source candles: ${z.sourceCandles.map(escape).join(', ')}</p></article>`).join('')}</div><p class="ta-muted">Analysis uses candles through ${escape(analysis.asOf)}. Drag the chart to explore candles; use zoom controls to adjust the view. Confidence describes the strength of the setup, not a measured win rate.</p>`;
            }
            catch (err) {
                if (revision === currentRevision)
                    $('ta-status').textContent = err.message;
            }
            finally {
                busy = false;
                button.disabled = !live || !candles.length || feedStale;
                button.textContent = 'Analyze & mark POI';
            }
        });
        refreshGold();
    }
    // -------------------------------------------------------------------------
    // INITIALIZATION
    // -------------------------------------------------------------------------
    initTheme();
    initNavigation();
    initTechnicalAnalysis();
    setupEventListeners();
    // Initialize Views
    renderCalendar();
    renderCockpit();
    renderExogenous();
    renderRows();
    renderDetail();
    connectService();
    loadWorkspace();
    updateAllTimestamps();
    // Expose global for debugging and external integrations
    window.showToast = showToast;
    window.quantraTerminal = {
        state,
        summary,
        computeMacroCalculations,
        setTheme,
        switchView,
        showToast,
        calendarSurprise,
        scoreContribution
    };
})();
