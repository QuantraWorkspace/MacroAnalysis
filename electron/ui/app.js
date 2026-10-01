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
        calUpcomingOnly: true,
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
            setTheme(nextTheme, true);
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
        renderKelly();
        if (notify) {
            showToast(`Switched to ${theme === 'dark' ? 'Obsidian Pro Dark' : 'Platinum Executive Light'}`, theme === 'dark' ? 'moon' : 'sun');
        }
    }
    // -------------------------------------------------------------------------
    // LIVE WORLD CLOCKS
    // -------------------------------------------------------------------------
    function updateWorldClocks() {
        const now = new Date();
        const utcHours = String(now.getUTCHours()).padStart(2, '0');
        const utcMinutes = String(now.getUTCMinutes()).padStart(2, '0');
        const utcSeconds = String(now.getUTCSeconds()).padStart(2, '0');
        const elUtc = $('clock-utc');
        if (elUtc)
            elUtc.textContent = `${utcHours}:${utcMinutes}:${utcSeconds}`;
        // New York (America/New_York)
        try {
            const nyTime = new Intl.DateTimeFormat('en-US', {
                timeZone: 'America/New_York',
                hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
            }).format(now);
            const elNy = $('clock-ny');
            if (elNy)
                elNy.textContent = nyTime;
        }
        catch { }
        // London (Europe/London)
        try {
            const lonTime = new Intl.DateTimeFormat('en-GB', {
                timeZone: 'Europe/London',
                hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
            }).format(now);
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
    function switchView(targetView) {
        state.view = targetView;
        document.querySelectorAll('.nav-tab-btn').forEach(b => b.classList.toggle('active', b.dataset.view === targetView));
        document.querySelectorAll('.view-section').forEach(sec => sec.classList.toggle('active', sec.id === `view-${targetView}`));
        if (targetView === 'cockpit')
            renderCockpit();
        if (targetView === 'exogenous')
            renderExogenous();
        if (targetView === 'kelly')
            renderKelly();
        if (targetView === 'observatory') {
            renderRows();
            renderDetail();
        }
        if (targetView === 'calendar')
            renderCalendar();
        if (typeof lucide !== 'undefined') {
            try {
                lucide.createIcons();
            }
            catch (e) { }
        }
    }
    function initNavigation() {
        document.querySelectorAll('.nav-tab-btn').forEach(btn => {
            btn.addEventListener('click', () => switchView(btn.dataset.view));
        });
        // Keyboard Shortcuts (1-5 for tabs, R for refresh, E for export, T for theme)
        document.addEventListener('keydown', e => {
            if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA')
                return;
            if (e.key === '1') {
                e.preventDefault();
                switchView('calendar');
            }
            if (e.key === '2') {
                e.preventDefault();
                switchView('cockpit');
            }
            if (e.key === '3') {
                e.preventDefault();
                switchView('exogenous');
            }
            if (e.key === '4') {
                e.preventDefault();
                switchView('kelly');
            }
            if (e.key === '5') {
                e.preventDefault();
                switchView('observatory');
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
    function closeAnalysisModal() {
        const m = $('analysis-detail-modal');
        if (m)
            m.classList.remove('open');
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
                val: gdp.curr, score, unit: '% YoY',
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
    function renderCockpit() {
        const calc = computeMacroCalculations();
        // 1. Update KPI Strip
        $('kpi-score-val').textContent = (calc.netScore >= 0 ? '+' : '') + calc.netScore.toFixed(1);
        $('kpi-score-pill').textContent = calc.stance.split('/')[0].trim();
        $('kpi-score-pill').className = `kpi-pill ${calc.stancePill}`;
        $('kpi-score-desc').textContent = calc.stanceDesc;
        $('kpi-score-card').className = `kpi-card ${calc.cardClass}`;
        $('kpi-score-meter').style.width = `${Math.min(100, Math.max(5, (calc.netScore + 100) / 2))}%`;
        $('kpi-regime-val').textContent = calc.regimeName.split(':')[1]?.trim() || calc.regimeName;
        $('kpi-regime-pill').textContent = calc.regimeName.split(':')[0]?.trim() || 'REGIME';
        $('kpi-regime-pill').className = `kpi-pill ${calc.regimePill}`;
        $('kpi-regime-desc').textContent = calc.regimeDesc;
        $('scorecard-total-badge').textContent = `Net: ${(calc.netScore >= 0 ? '+' : '') + calc.netScore.toFixed(1)} / 100`;
        $('regime-coord-badge').textContent = `Growth ${calc.growthAvg >= 0 ? '+' : ''}${calc.growthAvg.toFixed(1)} · Infl ${calc.inflAvg >= 0 ? '+' : ''}${calc.inflAvg.toFixed(1)}`;
        $('cockpit-regime-title').textContent = calc.regimeName;
        $('cockpit-regime-title').className = `regime-badge ${calc.regimePill}`;
        $('cockpit-regime-text').textContent = calc.regimeDesc;
        // 2. Render Scorecard Table
        renderScorecardTable(calc);
        // 3. Render Quadrant Matrix Chart
        renderQuadrantChart(calc.growthAvg, calc.inflAvg);
        // 4. Render Playbooks
        renderPlaybooks(state.playbookRegime === 'actual' ? calc.regimeId : state.playbookRegime);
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
                const color = item.score > 0.5 ? 'var(--bullish)' : item.score < -0.5 ? 'var(--bearish)' : 'var(--neutral)';
                const valStr = number(item.val, item.unit.startsWith('%') ? 2 : 1) + ' ' + item.unit;
                const widthPct = Math.min(50, Math.abs(item.score) * 5);
                const leftPct = item.score >= 0 ? 50 : 50 - widthPct;
                html += `<tr class="scorecard-row-interactive" data-id="${item.id}" title="Click to view full history chart in Observatory">
          <td>
            <strong>${escape(item.name)}</strong>
            <span class="date-sub">${escape(item.group)}</span>
          </td>
          <td style="font-family: var(--font-mono); font-weight: 700; color: var(--text-highlight);">${valStr}</td>
          <td>
            <div class="score-bar-wrap">
              <span class="score-pill" style="color: ${color};">${item.score >= 0 ? '+' : ''}${item.score.toFixed(1)}</span>
              <div class="score-bar-track">
                <div class="score-bar-fill" style="left: ${leftPct}%; width: ${widthPct}%; background: ${color};"></div>
              </div>
            </div>
          </td>
          <td>
            <span class="badge-pill" style="font-size: 10px; margin-right: 6px; font-weight: 700;">${escape(item.state)}</span>
            <span style="color: var(--text-secondary); font-size: 11px;">${escape(item.comment)}</span>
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
    function renderPlaybooks(regimeId) {
        const playbooks = {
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
        const cards = playbooks[regimeId] || playbooks.reflation;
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
    // VIEW 2: EXOGENOUS FX MATRIX
    // -------------------------------------------------------------------------
    function renderExogenous() {
        const t10 = getLatestIndicatorPair('treasury').curr || 4.68;
        const ff = (getLatestIndicatorPair('fedfunds').curr || 3.63) + (state.exoSpreadShift / 100);
        const gdp = getLatestIndicatorPair('gdp').curr || 1.5;
        const auYield = 4.22;
        const bundYield = 2.45;
        const jgbYield = 1.05;
        const pairs = [
            {
                pair: 'AUD/USD',
                name: 'Australian Dollar vs US Dollar',
                proxy: 'Global Cyclical Demand & Commodity Terms of Trade Proxy',
                bias: (auYield - t10) < -0.3 ? 'BEARISH AUD/USD' : 'NEUTRAL AUD/USD',
                biasClass: (auYield - t10) < -0.3 ? 'bg-bearish' : 'bg-neutral',
                netScore: `${Math.round(((auYield - t10) * 80) - 20)} / 100`,
                drivers: [
                    { name: '10Y Yield Spread', foreign: `AU 10Y: ${auYield}%`, us: `US 10Y: ${number(t10, 2)}%`, spread: `${number((auYield - t10) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Relative GDP Growth', foreign: 'AU: 1.10%', us: `US: ${number(gdp, 1)}%`, spread: `${number(1.10 - gdp, 1)}%`, favors: 'USD' },
                    { name: 'Terms of Trade (Iron Ore/Coal)', foreign: 'China Demand Cooling', us: 'Domestic Energy Autonomy', spread: 'Negative Shock', favors: 'USD' },
                    { name: 'Central Bank Policy Stance', foreign: 'RBA Cash: 4.10%', us: `Fed Funds: ${number(ff, 2)}%`, spread: `${number((4.10 - ff) * 100, 0)} bps`, favors: (4.10 - ff) > 0 ? 'AUD' : 'USD' }
                ],
                thesis: `The US holds a +${number(Math.abs(auYield - t10) * 100, 0)} bps bond yield advantage. Combined with cooling Chinese industrial demand for Australian iron ore and coal exports, fundamental pressure remains to the downside for AUD/USD.`
            },
            {
                pair: 'EUR/USD',
                name: 'Euro vs US Dollar',
                proxy: 'Central Bank Monetary Divergence & Energy Terms of Trade',
                bias: 'BEARISH EUR/USD',
                biasClass: 'bg-bearish',
                netScore: `${Math.round(((3.00 - ff) * 30) - 40)} / 100`,
                drivers: [
                    { name: 'Policy Rate Differential', foreign: 'ECB: 3.00%', us: `Fed: ${number(ff, 2)}%`, spread: `${number((3.00 - ff) * 100, 0)} bps`, favors: 'USD' },
                    { name: '10Y Benchmark Spread (Bunds)', foreign: `Bund: ${bundYield}%`, us: `US 10Y: ${number(t10, 2)}%`, spread: `${number((bundYield - t10) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Economic Growth Spread', foreign: 'Eurozone: 0.40%', us: `US: ${number(gdp, 1)}%`, spread: `${number(0.40 - gdp, 1)}%`, favors: 'USD' },
                    { name: 'Manufacturing Sector Health', foreign: 'Germany PMI: <44', us: 'US ISM: >50', spread: 'Transatlantic Gap', favors: 'USD' }
                ],
                thesis: `A +${number((ff - 3.00) * 100, 0)} bps policy rate divergence combined with persistent European industrial friction and energy cost friction makes EUR/USD structurally vulnerable against USD carry.`
            },
            {
                pair: 'USD/JPY',
                name: 'US Dollar vs Japanese Yen',
                proxy: 'Unhedged Yield Differential & Macro Carry Trade Engine',
                bias: 'BULLISH USD/JPY',
                biasClass: 'bg-bullish',
                netScore: `+${Math.min(95, Math.round(((t10 - jgbYield) * 18) + 10))} / 100`,
                drivers: [
                    { name: '10Y Yield Spread', foreign: `JGB 10Y: ${jgbYield}%`, us: `US 10Y: ${number(t10, 2)}%`, spread: `+${number((t10 - jgbYield) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Policy Rate Differential', foreign: 'BOJ: 0.25%', us: `Fed: ${number(ff, 2)}%`, spread: `+${number((ff - 0.25) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Real Carry Incentive', foreign: 'Negative JPY Carry', us: 'Positive Roll Yield', spread: 'Strong Carry Inflow', favors: 'USD' },
                    { name: 'Intervention Risk', foreign: 'MoF Jawboning Alert', us: 'Treasury Passivity', spread: 'Tail Risk Only', favors: 'Risk Watch' }
                ],
                thesis: `With a staggering +${number((t10 - jgbYield) * 100, 0)} bps yield spread, the unhedged carry trade continues to pump capital out of JPY and into USD. The principal tactical trading risk is sudden Ministry of Finance (MoF) currency intervention.`
            }
        ];
        $('exo-pairs-container').innerHTML = pairs.map(p => `
      <div class="pair-card">
        <div class="pair-card-header">
          <div>
            <div class="pair-title">${escape(p.pair)}</div>
            <div class="pair-proxy">${escape(p.name)}</div>
            <div style="font-size: 10px; color: var(--text-muted); margin-top: 2px;">${escape(p.proxy)}</div>
          </div>
          <div class="pair-score-box">
            <div class="pair-net-score text-cyan">${p.netScore}</div>
            <span class="pair-bias-badge ${p.biasClass}">${p.bias}</span>
          </div>
        </div>

        <table class="pair-drivers-table">
          <thead>
            <tr>
              <th>Driver</th>
              <th>Foreign</th>
              <th>United States</th>
              <th>Net Spread</th>
              <th style="text-align: right;">Favors</th>
            </tr>
          </thead>
          <tbody>
            ${p.drivers.map(d => `
              <tr>
                <td><strong>${escape(d.name)}</strong></td>
                <td>${escape(d.foreign)}</td>
                <td>${escape(d.us)}</td>
                <td style="font-family: var(--font-mono); font-weight: 700; color: var(--text-highlight);">${escape(d.spread)}</td>
                <td style="text-align: right;"><span class="badge-pill" style="font-size: 9px;">${escape(d.favors)}</span></td>
              </tr>
            `).join('')}
          </tbody>
        </table>

        <div class="pair-thesis">
          <strong>Macro Thesis:</strong> ${escape(p.thesis)}
        </div>
      </div>
    `).join('');
    }
    // -------------------------------------------------------------------------
    // VIEW 3: KELLY RISK SIZER & MONTE CARLO PROJECTION
    // -------------------------------------------------------------------------
    function renderKelly() {
        const balance = parseFloat($('kelly-account').value) || 100000;
        const winRate = (parseFloat($('kelly-winrate').value) || 40) / 100;
        const r = parseFloat($('kelly-r').value) || 3.0;
        const stopPips = parseFloat($('kelly-stop').value) || 50;
        const profile = $('kelly-fraction').value;
        // Kelly Formulas
        const fullKelly = winRate - ((1.0 - winRate) / r);
        const halfKelly = fullKelly * 0.5;
        const quarterKelly = fullKelly * 0.25;
        const chosenKelly = profile === 'full' ? fullKelly : profile === 'quarter' ? quarterKelly : halfKelly;
        const safeKelly = Math.max(0, chosenKelly);
        const riskDollars = balance * safeKelly;
        const breakevenWinRate = 1.0 / (1.0 + r);
        const ev = (winRate * r) - (1.0 - winRate);
        // Standard Lot ($10 per pip for 1.0 lot)
        const pipDollarRisk = riskDollars / Math.max(1, stopPips);
        const recommendedLots = pipDollarRisk / 10.0;
        const units = recommendedLots * 100000;
        const maxTrades = safeKelly > 0.005 ? Math.min(25, Math.floor(1.0 / safeKelly)) : 1;
        // Update displays
        $('val-account').textContent = `$${number(balance, 0)}`;
        $('val-winrate').textContent = `${number(winRate * 100, 0)}%`;
        $('val-r').textContent = `${number(r, 1)} R`;
        $('val-stop').textContent = `${number(stopPips, 0)} pips`;
        $('kelly-risk-pct').textContent = (safeKelly * 100).toFixed(1) + '%';
        $('kelly-risk-dollars').textContent = `$${number(riskDollars, 0)} Risk Capital`;
        $('kelly-lots').textContent = `${number(recommendedLots, 1)} Lots`;
        $('kelly-units').textContent = `${number(units, 0)} Units ($${number(pipDollarRisk, 1)}/pip)`;
        $('kelly-breakeven').textContent = `${(breakevenWinRate * 100).toFixed(1)}%`;
        $('kelly-breakeven-desc').textContent = `With R = ${number(r, 1)}, you can lose ${(100 - breakevenWinRate * 100).toFixed(0)}% of trades and break even!`;
        $('kelly-ev').textContent = `${ev >= 0 ? '+' : ''}${ev.toFixed(2)} R`;
        $('kelly-max-trades').textContent = `${maxTrades} positions`;
        // Render Monte Carlo Projection Chart
        renderKellySimulation(balance, winRate, r, halfKelly, fullKelly);
    }
    function renderKellySimulation(balance, winRate, r, halfK, fullK) {
        const root = $('kelly-sim-chart');
        if (!root)
            return;
        const w = root.clientWidth || 600;
        const h = 200;
        const pad = 36;
        const numTrades = 50;
        // Deterministic pseudo-random seed sequence for consistent comparative visualization
        let curveHalf = [balance];
        let curveFull = [balance];
        let curveFixed = [balance];
        const safeHalf = Math.max(0.01, Math.min(0.25, halfK));
        const safeFull = Math.max(0.02, Math.min(0.50, fullK));
        const fixedRisk = 0.01; // 1% fixed
        let curH = balance;
        let curF = balance;
        let curFix = balance;
        // Generate simulation points
        for (let i = 1; i <= numTrades; i++) {
            // Deterministic pseudo win based on expected winRate distribution
            const isWin = ((i * 17 + 23) % 100) < (winRate * 100);
            // Half-Kelly
            if (isWin)
                curH += curH * safeHalf * r;
            else
                curH -= curH * safeHalf;
            // Full Kelly (Aggressive volatility)
            if (isWin)
                curF += curF * safeFull * r;
            else
                curF -= curF * safeFull;
            // Fixed 1% Risk
            if (isWin)
                curFix += curFix * fixedRisk * r;
            else
                curFix -= curFix * fixedRisk;
            curveHalf.push(Math.max(100, curH));
            curveFull.push(Math.max(100, curF));
            curveFixed.push(Math.max(100, curFix));
        }
        const allVals = [...curveHalf, ...curveFull, ...curveFixed];
        const minVal = Math.min(...allVals);
        const maxVal = Math.max(...allVals);
        const x = idx => pad + (idx / numTrades) * (w - pad * 2);
        const y = val => h - pad - ((Math.log10(val) - Math.log10(minVal)) / (Math.log10(maxVal) - Math.log10(minVal) || 1)) * (h - pad * 2);
        const makePath = arr => arr.map((v, i) => `${i === 0 ? 'M' : 'L'} ${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
        const pathHalf = makePath(curveHalf);
        const pathFull = makePath(curveFull);
        const pathFixed = makePath(curveFixed);
        root.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="100%">
        <!-- Gridlines -->
        <line x1="${pad}" y1="${pad}" x2="${w - pad}" y2="${pad}" stroke="var(--chart-grid)" stroke-width="1"/>
        <line x1="${pad}" y1="${h / 2}" x2="${w - pad}" y2="${h / 2}" stroke="var(--chart-grid)" stroke-width="1"/>
        <line x1="${pad}" y1="${h - pad}" x2="${w - pad}" y2="${h - pad}" stroke="var(--chart-grid)" stroke-width="1"/>

        <!-- Curves -->
        <!-- Fixed 1% (Emerald) -->
        <path d="${pathFixed}" fill="none" stroke="#10b981" stroke-width="1.8" opacity="0.8"/>
        <!-- Full Kelly (Purple) -->
        <path d="${pathFull}" fill="none" stroke="#a855f7" stroke-width="1.8" stroke-dasharray="4 2" opacity="0.7"/>
        <!-- Half-Kelly (Cyan) - Prime Hero Line -->
        <path d="${pathHalf}" fill="none" stroke="#00d2ff" stroke-width="2.5"/>

        <!-- Axis Labels -->
        <text x="${pad}" y="${h - 10}" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">Trade 1</text>
        <text x="${w - pad}" y="${h - 10}" text-anchor="end" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">Trade 50</text>
        <text x="${w - pad - 6}" y="${y(curveHalf[curveHalf.length - 1]) - 6}" text-anchor="end" fill="#00d2ff" font-size="11" font-weight="700" font-family="var(--font-mono)">Half-Kelly: $${number(curveHalf[curveHalf.length - 1], 0)}</text>
      </svg>
    `;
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
        const history = state.history === 'all' ? points : points.filter(p => p[0].slice(0, 7) > monthShift(last[0], -120).slice(0, 7));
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
        // Sort visible indicators
        visible.sort((a, b) => {
            const sumA = summary(a);
            const sumB = summary(b);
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
                const r = summary(s);
                const age = r.last ? (new Date() - new Date(r.last[0])) / 86400000 : 0;
                const status = s.status === 'refresh_failed' ? ' · refresh failed' : age > (s.step === 3 ? 220 : 100) ? ' · older reading' : s.status === 'manual_snapshot' ? ' · manual snapshot' : '';
                html += `
          <tr class="indicator-row ${s.id === state.selected ? 'selected' : ''}" data-id="${s.id}">
            <td>
              <button class="indicator-name-btn indicator-button" data-id="${s.id}">${escape(s.name)}</button>
              <span class="date-sub">${r.last ? dateLabel(r.last[0]) : 'No observation'}${status}</span>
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
        if (!result)
            return;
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
            $('connection-status').innerHTML = '<span style="color: var(--bullish);">● Desktop Terminal Ready · Local FRED & Intelligent Engine Connected</span>';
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
    const eventResearchCache = new Map();
    async function renderCalendar() {
        const tbody = $('calendar-rows');
        if (!tbody)
            return;
        if (!calendarData) {
            tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 30px;"><i data-lucide="refresh-cw" class="spin" style="width: 14px; height: 14px; vertical-align: middle; margin-right: 6px;"></i> Fetching economic calendar from Forex Factory...</td></tr>';
            if (typeof lucide !== 'undefined') {
                try {
                    lucide.createIcons();
                }
                catch (e) { }
            }
            try {
                if (window.electronAPI) {
                    calendarData = await window.electronAPI.getCalendar();
                }
                else {
                    // Fallback fetch
                    const res = await fetch('/api/calendar').catch(() => null);
                    calendarData = res ? await res.json() : { error: 'Calendar available in Electron workstation.' };
                }
            }
            catch (err) {
                tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--bearish); padding: 30px;">Error: ${escape(err.message)}</td></tr>`;
                return;
            }
        }
        if (calendarData.error) {
            tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--bearish); padding: 30px;">Error: ${escape(calendarData.error)}</td></tr>`;
            return;
        }
        let events = calendarData.events || [];
        // Filter by Period & Upcoming status
        const now = new Date();
        const nowMs = now.getTime();
        const todayLocal = now.toLocaleDateString('en-CA');
        const todayUTC = now.toISOString().slice(0, 10);
        const todayET = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(now);
        const tmrw = new Date(now.getTime() + 86400000);
        const tmrwLocal = tmrw.toLocaleDateString('en-CA');
        const tmrwUTC = tmrw.toISOString().slice(0, 10);
        const tmrwET = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(tmrw);
        // If Upcoming Only is active (default), filter out events whose scheduled time has already passed
        if (state.calUpcomingOnly) {
            events = events.filter(ev => {
                if (ev.timeKnown) {
                    return new Date(ev.date).getTime() > nowMs;
                }
                const evDateET = ev.dateET || ev.date.slice(0, 10);
                return evDateET >= todayET;
            });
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
            tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 30px;">No scheduled upcoming events matching current filters.</td></tr>';
            return;
        }
        const html = events.map(ev => {
            const d = new Date(ev.date);
            const day = d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
            const timeLocal = ev.timeKnown ? d.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' }) : 'Tentative';
            let countdown = '';
            if (ev.timeKnown) {
                const diffMs = d.getTime() - nowMs;
                if (diffMs > 0) {
                    const diffMins = Math.floor(diffMs / 60000);
                    if (diffMins < 60) {
                        countdown = `<span style="font-size: 10px; color: var(--accent-cyan); font-weight: 700; margin-left: 6px; background: var(--accent-cyan-bg); padding: 1px 5px; border-radius: 3px;">in ${diffMins}m</span>`;
                    }
                    else if (diffMins < 1440) {
                        const diffHours = Math.floor(diffMins / 60);
                        countdown = `<span style="font-size: 10px; color: var(--text-muted); margin-left: 6px;">in ${diffHours}h</span>`;
                    }
                }
                else {
                    countdown = `<span style="font-size: 10px; color: var(--text-muted); margin-left: 6px; font-style: italic;">Released</span>`;
                }
            }
            const impactClass = ev.impact === 'High' ? 'impact-badge-high' : ev.impact === 'Medium' ? 'impact-badge-med' : 'impact-badge-low';
            const isPast = ev.timeKnown ? (d.getTime() <= nowMs) : (ev.dateET ? ev.dateET < todayET : false);
            return `
        <tr>
          <td>
            <div style="font-weight: 700; color: var(--text-highlight);">${day}</div>
            <div style="font-size: 11px; color: var(--text-muted); font-family: var(--font-mono); display: flex; align-items: center; margin-top: 1px;">
              <span>${timeLocal}</span>
              ${countdown}
            </div>
          </td>
          <td>
            <a href="${escape(ev.sourceUrl)}" target="_blank" style="font-weight: 700; color: var(--text-highlight);">${escape(ev.title)}</a>
            <div style="font-size: 10px; color: var(--text-muted); font-family: var(--font-mono); margin-top: 2px;">USD · ID: ${escape(ev.id.slice(0, 8))}</div>
          </td>
          <td><span class="${impactClass}">${escape(ev.impact)}</span></td>
          <td style="font-family: var(--font-mono); color: var(--text-muted);">${escape(ev.previous || '—')}</td>
          <td style="font-family: var(--font-mono); font-weight: 700; color: var(--text-highlight);">${escape(ev.consensus || '—')}</td>
          <td id="pred-cell-${ev.id}">
            <span style="color: var(--text-muted); font-family: var(--font-mono); font-size: 11px;">—</span>
          </td>
          <td id="gold-cell-${ev.id}">
            <span style="color: var(--text-muted); font-family: var(--font-mono); font-size: 11px;">—</span>
          </td>
          <td id="research-cell-${ev.id}">
            <button class="btn-secondary" onclick="window.analyzeEvent('${ev.id}')" style="font-size: 10px; padding: 4px 8px; border-color: ${isPast ? 'rgba(255, 140, 0, 0.4)' : 'var(--border)'}; color: ${isPast ? '#ff9f43' : 'var(--text-secondary)'};" title="${isPast ? 'Run post-release analysis on actual number and why prediction was wrong/right' : 'Analyze release with Intelligent Engine'}">
              <i data-lucide="${isPast ? 'help-circle' : 'sparkles'}" style="width: 11px; height: 11px; color: ${isPast ? '#ff9f43' : 'var(--accent-cyan)'}; vertical-align: middle;"></i> ${isPast ? 'Why Wrong?' : 'Predict'}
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
            if (window.electronAPI && window.electronAPI.getEventResearch) {
                try {
                    const saved = await window.electronAPI.getEventResearch(ev.id);
                    const r = (saved && saved.research) ? saved.research : saved;
                    if (r && (r.blocks || r.prediction || r.summary || r.text || r.predictedValue || r.goldDirection || r.actualValue)) {
                        updateResearchCell(ev.id, saved, false);
                    }
                }
                catch { }
            }
        });
    }
    window.analyzeEvent = async function (eventId) {
        const cell = $(`research-cell-${eventId}`);
        const predCell = $(`pred-cell-${eventId}`);
        const goldCell = $(`gold-cell-${eventId}`);
        let ev = null;
        if (calendarData && Array.isArray(calendarData.events)) {
            ev = calendarData.events.find((e) => e.id === eventId);
        }
        const isPast = ev ? (ev.timeKnown ? (new Date(ev.date).getTime() <= Date.now()) : (ev.dateET ? ev.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()) : false)) : false;
        if (predCell) {
            predCell.innerHTML = `<span style="color: var(--accent-cyan); font-size: 10px; font-family: var(--font-mono);"><i data-lucide="refresh-cw" class="spin" style="width: 10px; height: 10px; vertical-align: middle; margin-right: 3px;"></i> ${isPast ? 'Fetching actual...' : 'Estimating...'}</span>`;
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
        if (r.actualValue && typeof r.actualValue === 'string')
            return r.actualValue.trim();
        if (Array.isArray(r.blocks)) {
            for (const b of r.blocks) {
                if (b && b.kind === 'paragraph' && b.text) {
                    const m = b.text.match(/(?:Official Actual Value|Actual Released Value|Actual Value|Actual Result)\s*:\s*([^\n*]+)/i);
                    if (m && m[1]) {
                        const token = m[1].trim().match(/^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)/);
                        return token ? token[1].trim() : m[1].trim().slice(0, 35);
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
        // 1. Update AI Prediction exact value column
        if (predCell) {
            if (actualVal) {
                predCell.innerHTML = `
          <div class="ai-pred-value-box">
            <div class="ai-pred-badge">
              <i data-lucide="sparkles" style="width: 10px; height: 10px;"></i>
              <span>Pred: ${escape(predValue || '—')}</span>
            </div>
            <div style="font-size: 10px; font-weight: 700; color: #ff5a5f; margin-top: 3px; font-family: var(--font-mono); display: flex; align-items: center; justify-content: center; gap: 4px;">
              <span style="color: var(--text-muted); font-size: 9px;">ACT:</span> <span style="color: var(--text-highlight);">${escape(actualVal)}</span>
            </div>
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
          <div class="ai-pred-value-box">
            <div class="ai-pred-badge ${toneClass}">
              <i data-lucide="sparkles" style="width: 11px; height: 11px; vertical-align: middle;"></i>
              <span>${escape(predValue)}</span>
            </div>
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
                predCell.innerHTML = '<span style="color: var(--text-muted); font-family: var(--font-mono); font-size: 11px;">—</span>';
            }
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
                goldCell.innerHTML = '<span style="color: var(--text-muted); font-family: var(--font-mono); font-size: 11px;">—</span>';
            }
        }
        // 3. Update AI Analysis column
        if (cell) {
            if (isPostRelease) {
                cell.innerHTML = `
          <button class="btn-primary" onclick="window.viewEventAnalysis('${eventId}')" style="font-size: 10px; padding: 4px 8px; display: inline-flex; align-items: center; gap: 4px; font-weight: 700; background: linear-gradient(135deg, rgba(255, 90, 95, 0.16), rgba(255, 140, 0, 0.16)); border: 1px solid rgba(255, 90, 95, 0.6); color: #ff5a5f; border-radius: var(--radius-sm); cursor: pointer;" title="View post-mortem on why prediction succeeded or failed">
            <i data-lucide="file-text" style="width: 11px; height: 11px;"></i> Post-Mortem
          </button>
        `;
            }
            else {
                cell.innerHTML = `
          <button class="btn-primary" onclick="window.viewEventAnalysis('${eventId}')" style="font-size: 10px; padding: 4px 10px; display: inline-flex; align-items: center; gap: 5px; font-weight: 700; background: linear-gradient(135deg, rgba(0, 212, 255, 0.16), rgba(0, 102, 255, 0.16)); border: 1px solid var(--accent-cyan); color: var(--accent-cyan); border-radius: var(--radius-sm); cursor: pointer; transition: all 0.2s ease;">
            <i data-lucide="file-text" style="width: 11px; height: 11px;"></i> View Details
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
    async function openAnalysisModal(eventId) {
        const modal = $('analysis-detail-modal');
        if (!modal)
            return;
        let ev = null;
        if (calendarData && Array.isArray(calendarData.events)) {
            ev = calendarData.events.find((e) => e.id === eventId);
        }
        const isPast = ev ? (ev.timeKnown ? (new Date(ev.date).getTime() <= Date.now()) : (ev.dateET ? ev.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()) : false)) : false;
        let rData = eventResearchCache.get(eventId);
        if (!rData && window.electronAPI && window.electronAPI.getEventResearch) {
            try {
                rData = await window.electronAPI.getEventResearch(eventId);
                if (rData)
                    eventResearchCache.set(eventId, rData);
            }
            catch (e) { }
        }
        const r = (rData && rData.research) ? rData.research : rData;
        const predValue = r ? extractPredictedValue(r) : '';
        const goldDir = r ? extractGoldDirection(r) : '';
        const actualVal = extractActualValue(r);
        const outcome = extractPredictionOutcome(r);
        const whyWrong = extractWhyWrong(r);
        const isPostRelease = !!(r && (r.isPostRelease || actualVal));
        const isGoldBull = /bullish|up/i.test(goldDir);
        const isGoldBear = /bearish|down/i.test(goldDir);
        const goldColor = isGoldBull ? 'var(--bullish)' : isGoldBear ? 'var(--bearish)' : 'var(--text-muted)';
        const goldIcon = isGoldBull ? 'trending-up' : isGoldBear ? 'trending-down' : 'minus';
        const titleEl = $('modal-event-title');
        const metaEl = $('modal-event-meta');
        if (titleEl)
            titleEl.textContent = ev ? ev.title : 'Economic Event Analysis';
        if (metaEl) {
            const dateStr = ev ? (ev.date ? new Date(ev.date).toLocaleString([], { dateStyle: 'full', timeStyle: 'short' }) : ev.dateET) : '';
            metaEl.textContent = `${ev ? (ev.currency || 'USD') + ' · ' : ''}${dateStr} · Event ID: ${eventId.slice(0, 8)}`;
        }
        const metricsEl = $('modal-metrics-bar');
        if (metricsEl) {
            const impactClass = ev ? (ev.impact === 'High' ? 'impact-badge-high' : ev.impact === 'Medium' ? 'impact-badge-med' : 'impact-badge-low') : 'impact-badge-low';
            if (isPostRelease) {
                metricsEl.style.gridTemplateColumns = 'repeat(auto-fit, minmax(110px, 1fr))';
                metricsEl.innerHTML = `
          <div style="background: var(--bg-card); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid var(--border);">
            <div style="font-size: 10px; color: var(--text-muted); text-transform: uppercase; font-weight: 700;">Market Impact</div>
            <div style="margin-top: 5px;"><span class="${impactClass}">${escape(ev ? ev.impact : '—')}</span></div>
          </div>
          <div style="background: var(--bg-card); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid var(--border);">
            <div style="font-size: 10px; color: var(--text-muted); text-transform: uppercase; font-weight: 700;">Previous</div>
            <div style="font-size: 14px; font-weight: 800; font-family: var(--font-mono); color: var(--text-muted); margin-top: 4px;">${escape(ev ? ev.previous || '—' : '—')}</div>
          </div>
          <div style="background: var(--bg-card); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid var(--border);">
            <div style="font-size: 10px; color: var(--text-muted); text-transform: uppercase; font-weight: 700;">Forecast (Consensus)</div>
            <div style="font-size: 14px; font-weight: 800; font-family: var(--font-mono); color: var(--text-highlight); margin-top: 4px;">${escape(ev ? ev.consensus || '—' : '—')}</div>
          </div>
          <div style="background: rgba(0, 212, 255, 0.08); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid rgba(0, 212, 255, 0.35);">
            <div style="font-size: 10px; color: var(--accent-cyan); text-transform: uppercase; font-weight: 800; letter-spacing: 0.5px;">Intelligent Prediction</div>
            <div style="font-size: 14px; font-weight: 800; font-family: var(--font-mono); color: var(--accent-cyan); margin-top: 4px;">${escape(predValue || '—')}</div>
          </div>
          <div style="background: rgba(255, 90, 95, 0.08); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid rgba(255, 90, 95, 0.4);">
            <div style="font-size: 10px; color: #ff5a5f; text-transform: uppercase; font-weight: 800; letter-spacing: 0.5px;">Official Actual</div>
            <div style="font-size: 14px; font-weight: 800; font-family: var(--font-mono); color: #ff5a5f; margin-top: 4px;">${escape(actualVal || 'Released')}</div>
          </div>
          <div style="background: rgba(255, 215, 0, 0.06); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid rgba(255, 215, 0, 0.28);">
            <div style="font-size: 10px; color: #ffd700; text-transform: uppercase; font-weight: 800; letter-spacing: 0.5px;">Gold (XAU) Bias</div>
            <div style="font-size: 13px; font-weight: 800; font-family: var(--font-mono); color: ${goldColor}; margin-top: 4px; display: flex; align-items: center; gap: 4px;">
              <i data-lucide="${goldIcon}" style="width: 12px; height: 12px;"></i>
              <span>${escape(goldDir || 'Neutral')}</span>
            </div>
          </div>
        `;
            }
            else {
                metricsEl.style.gridTemplateColumns = 'repeat(5, 1fr)';
                metricsEl.innerHTML = `
          <div style="background: var(--bg-card); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid var(--border);">
            <div style="font-size: 10px; color: var(--text-muted); text-transform: uppercase; font-weight: 700;">Market Impact</div>
            <div style="margin-top: 5px;"><span class="${impactClass}">${escape(ev ? ev.impact : '—')}</span></div>
          </div>
          <div style="background: var(--bg-card); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid var(--border);">
            <div style="font-size: 10px; color: var(--text-muted); text-transform: uppercase; font-weight: 700;">Previous</div>
            <div style="font-size: 15px; font-weight: 800; font-family: var(--font-mono); color: var(--text-muted); margin-top: 4px;">${escape(ev ? ev.previous || '—' : '—')}</div>
          </div>
          <div style="background: var(--bg-card); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid var(--border);">
            <div style="font-size: 10px; color: var(--text-muted); text-transform: uppercase; font-weight: 700;">Forecast (Consensus)</div>
            <div style="font-size: 15px; font-weight: 800; font-family: var(--font-mono); color: var(--text-highlight); margin-top: 4px;">${escape(ev ? ev.consensus || '—' : '—')}</div>
          </div>
          <div style="background: rgba(0, 212, 255, 0.08); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid rgba(0, 212, 255, 0.35);">
            <div style="font-size: 10px; color: var(--accent-cyan); text-transform: uppercase; font-weight: 800; letter-spacing: 0.5px;">Intelligent Prediction</div>
            <div style="font-size: 15px; font-weight: 800; font-family: var(--font-mono); color: var(--accent-cyan); margin-top: 3px; display: flex; align-items: center; gap: 5px;">
              <i data-lucide="sparkles" style="width: 12px; height: 12px;"></i>
              <span>${escape(predValue || 'Pending')}</span>
            </div>
          </div>
          <div style="background: rgba(255, 215, 0, 0.06); padding: 10px 14px; border-radius: var(--radius-sm); border: 1px solid rgba(255, 215, 0, 0.28);">
            <div style="font-size: 10px; color: #ffd700; text-transform: uppercase; font-weight: 800; letter-spacing: 0.5px;">Gold (XAU) Bias</div>
            <div style="font-size: 14px; font-weight: 800; font-family: var(--font-mono); color: ${goldColor}; margin-top: 3px; display: flex; align-items: center; gap: 5px;">
              <i data-lucide="${goldIcon}" style="width: 13px; height: 13px;"></i>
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
          <div style="background: rgba(255, 90, 95, 0.08); border: 1px solid rgba(255, 90, 95, 0.35); border-radius: var(--radius-md); padding: 14px 18px; margin-bottom: 20px;">
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px;">
              <span style="font-size: 11px; font-weight: 800; color: #ff5a5f; text-transform: uppercase; letter-spacing: 0.5px; display: inline-flex; align-items: center; gap: 6px;">
                <i data-lucide="alert-triangle" style="width: 13px; height: 13px;"></i> Post-Release Forensic Error Analysis
              </span>
              ${outcome ? `<span style="font-size: 10px; font-weight: 700; font-family: var(--font-mono); color: #ff5a5f; background: rgba(255, 90, 95, 0.15); border: 1px solid rgba(255, 90, 95, 0.3); padding: 2px 7px; border-radius: 4px;">${escape(outcome)}</span>` : ''}
            </div>
            <div style="font-size: 13px; font-weight: 700; color: var(--text-highlight); margin-bottom: 6px;">Why The Prediction Was Wrong (or Right):</div>
            <div style="font-size: 12px; line-height: 1.6; color: var(--text-main);">${escape(whyWrong || 'Forensic breakdown of surprise components and leading indicator divergence below.')}</div>
          </div>
        `;
            }
            else if (isPast) {
                topHeroBanner = `
          <div style="background: rgba(255, 140, 0, 0.08); border: 1px solid rgba(255, 140, 0, 0.4); border-radius: var(--radius-md); padding: 12px 16px; margin-bottom: 18px; display: flex; align-items: center; justify-content: space-between; gap: 12px;">
            <div>
              <div style="font-weight: 700; color: #ff9f43; font-size: 12px; display: flex; align-items: center; gap: 6px;">
                <i data-lucide="info" style="width: 14px; height: 14px;"></i> This economic release has already come out!
              </div>
              <div style="color: var(--text-muted); font-size: 11px; margin-top: 3px;">Run forensic post-mortem to discover the official actual released number and analyze why the prediction was wrong or right.</div>
            </div>
            <button class="btn-primary" onclick="window.runPostMortem('${eventId}')" style="font-size: 11px; padding: 6px 14px; font-weight: 700; background: linear-gradient(135deg, rgba(255, 90, 95, 0.2), rgba(255, 140, 0, 0.2)); border: 1px solid #ff5a5f; color: #ff5a5f; flex-shrink: 0; display: inline-flex; align-items: center; gap: 5px;">
              <i data-lucide="zap" style="width: 12px; height: 12px;"></i> Analyze Why Wrong
            </button>
          </div>
        `;
            }
            if (r && Array.isArray(r.blocks) && r.blocks.length > 0) {
                let sectionsHtml = topHeroBanner;
                let currentSectionTitle = '';
                let currentSectionIcon = 'info';
                let currentParagraphs = [];
                const flushSection = () => {
                    if (currentSectionTitle && currentParagraphs.length > 0) {
                        const isSourceSection = currentSectionTitle.toLowerCase().includes('sources and indicators') || currentSectionTitle.toLowerCase().includes('indicators analyzed');
                        const isMathSection = currentSectionTitle.toLowerCase().includes('quantitative component') || currentSectionTitle.toLowerCase().includes('component build-up') || currentSectionTitle.toLowerCase().includes('mathematical');
                        const cardStyle = isSourceSection
                            ? 'border-left: 3px solid var(--accent-cyan); background: rgba(0, 212, 255, 0.03);'
                            : isMathSection
                                ? 'border-left: 3px solid var(--accent-purple); background: rgba(168, 85, 247, 0.04);'
                                : '';
                        sectionsHtml += `
              <div class="analysis-section-card" style="${cardStyle}">
                <div class="section-title" style="${isMathSection ? 'color: var(--accent-purple);' : ''}">
                  <i data-lucide="${currentSectionIcon}" style="width: 14px; height: 14px;"></i>
                  <span>${escape(sanitizeEngineText(currentSectionTitle))}</span>
                </div>
                ${currentParagraphs.map(p => {
                            let formattedText = escape(sanitizeEngineText(p.text));
                            if (isSourceSection) {
                                formattedText = formattedText.replace(/^[•\-*]\s*\*\*([^*]+)\*\*:\s*/i, '<span class="citation-agency-badge" style="margin-right: 6px;">$1</span> ');
                            }
                            const cits = Array.isArray(p.citations) && p.citations.length > 0 && !isSourceSection
                                ? ` <span class="citation-inline-badge">${p.citations.map(c => `[${c}]`).join(' ')}</span>`
                                : '';
                            return `<p style="margin-bottom: ${isSourceSection ? '8px' : '10px'};">${formattedText}${cits}</p>`;
                        }).join('')}
              </div>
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
                        if (currentSectionTitle) {
                            currentParagraphs.push({ text: b.text || '', citations: b.citations });
                        }
                    }
                }
                flushSection();
                // If goldDir was extracted or inferred and not yet in a section header, add transmission card
                if (goldDir && !sectionsHtml.toLowerCase().includes('gold direction')) {
                    sectionsHtml += `
            <div class="analysis-section-card" style="border-left: 3px solid #ffd700;">
              <div class="section-title" style="color: #ffd700;">
                <i data-lucide="coins" style="width: 14px; height: 14px;"></i>
                <span>Gold Direction (XAU/USD) Transmission</span>
              </div>
              <p>Based on macroeconomic transmission channels between US yield curves, USD strength, and real interest rate expectations, the event outcome implies a <strong>${escape(goldDir)}</strong> bias for Gold (XAU/USD).</p>
            </div>
          `;
                }
                if (Array.isArray(r.sources) && r.sources.length > 0) {
                    sectionsHtml += `
            <div class="analysis-section-card">
              <div class="section-title">
                <i data-lucide="shield-check" style="width: 14px; height: 14px; color: var(--accent-cyan);"></i>
                <span>Authoritative Sources & Official Data Citations (${r.sources.length})</span>
              </div>
              <div style="display: flex; flex-direction: column; gap: 8px;">
                ${r.sources.map((s) => `
                  <a href="${escape(s.url)}" target="_blank" class="analysis-citation-link">
                    <div style="display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1;">
                      <span class="citation-agency-badge">${escape(s.category || s.agency || 'Official Source')}</span>
                      <span style="font-weight: 600; color: var(--text-highlight); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escape(s.title || s.url)}</span>
                    </div>
                    <i data-lucide="external-link" style="width: 12px; height: 12px; flex-shrink: 0; color: var(--accent-cyan); margin-left: 8px;"></i>
                  </a>
                `).join('')}
              </div>
            </div>
          `;
                }
                bodyEl.innerHTML = sectionsHtml || '<p style="color: var(--text-muted);">No detailed report returned.</p>';
            }
            else if (r) {
                bodyEl.innerHTML = topHeroBanner + `
          <div class="analysis-section-card">
            <div class="section-title">
              <i data-lucide="file-text" style="width: 14px; height: 14px;"></i>
              <span>Intelligent Engine Report</span>
            </div>
            <p>${formatResearchContent(r)}</p>
          </div>
        `;
            }
            else {
                bodyEl.innerHTML = topHeroBanner || '<p style="color: var(--text-muted); text-align: center; padding: 30px;">No research available for this event yet.</p>';
            }
        }
        const modelEl = $('modal-model-name');
        if (modelEl)
            modelEl.textContent = 'Engine: Intelligent Engine';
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
        // Exogenous FX Rate Shift Slider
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
                showToast('Spread shift reset to baseline', 'refresh-cw');
            });
        }
        // Kelly Criterion Synchronized Form Inputs
        const syncKelly = (numId, rangeId) => {
            const num = $(numId);
            const range = $(rangeId);
            if (!num || !range)
                return;
            num.addEventListener('input', () => {
                range.value = num.value;
                renderKelly();
            });
            range.addEventListener('input', () => {
                num.value = range.value;
                renderKelly();
            });
        };
        syncKelly('kelly-account', 'kelly-account-range');
        syncKelly('kelly-winrate', 'kelly-winrate-range');
        syncKelly('kelly-r', 'kelly-r-range');
        syncKelly('kelly-stop', 'kelly-stop-range');
        $('kelly-fraction').addEventListener('change', renderKelly);
        $('kelly-reset-defaults').addEventListener('click', () => {
            $('kelly-account').value = 100000;
            $('kelly-account-range').value = 100000;
            $('kelly-winrate').value = 40;
            $('kelly-winrate-range').value = 40;
            $('kelly-r').value = 3.0;
            $('kelly-r-range').value = 3.0;
            $('kelly-stop').value = 50;
            $('kelly-stop-range').value = 50;
            $('kelly-fraction').value = 'half';
            renderKelly();
            showToast('Kelly parameters reset to standard', 'refresh-cw');
        });
        $('kelly-resimulate-btn').addEventListener('click', () => {
            renderKelly();
            showToast('Monte Carlo curve re-simulated', 'sparkles');
        });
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
        if (upcomingToggle) {
            upcomingToggle.addEventListener('change', () => {
                state.calUpcomingOnly = upcomingToggle.checked;
                renderCalendar();
            });
        }
        $('calendar-search').addEventListener('input', e => {
            state.calSearch = e.target.value;
            renderCalendar();
        });
        $('refresh-calendar').addEventListener('click', () => {
            calendarData = null;
            renderCalendar();
            showToast('Calendar refreshed from Forex Factory', 'refresh-cw');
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
    // -------------------------------------------------------------------------
    // INITIALIZATION
    // -------------------------------------------------------------------------
    initTheme();
    initNavigation();
    setupEventListeners();
    // Initialize Views
    renderCalendar();
    renderCockpit();
    renderExogenous();
    renderKelly();
    renderRows();
    renderDetail();
    connectService();
    // Expose global for debugging and external integrations
    window.showToast = showToast;
    window.quantraTerminal = {
        state,
        summary,
        computeMacroCalculations,
        setTheme,
        switchView,
        showToast
    };
})();
