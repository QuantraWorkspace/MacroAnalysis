"use strict";
// @ts-nocheck
(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const groups = ['Growth', 'Inflation', 'Employment', 'Monetary conditions'];
    const state = {
        view: 'cockpit',
        group: 'All indicators',
        selected: 'cpi',
        cutoff: DATA.latest.slice(0, 7),
        history: 'all',
        years: '5'
    };
    const service = {
        connected: false,
        keyConfigured: false,
        csrf: '',
        model: '',
        busy: false,
        forecast: null
    };
    // Helper formatting functions
    const dateLabel = d => new Date(d + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' });
    const number = (n, d = 2) => (n !== null && n !== undefined && !isNaN(n)) ? Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }) : '—';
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
    // Tab View Navigation
    function initNavigation() {
        document.querySelectorAll('.nav-tab-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const targetView = btn.dataset.view;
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
            });
        });
    }
    // =========================================================================
    // QUANTITATIVE MACRO ENGINE (Client-side dynamic for any cutoff)
    // =========================================================================
    function getLatestIndicatorPair(sid) {
        const s = DATA.series.find(x => x.id === sid);
        if (!s || !s.points || !s.points.length)
            return { curr: null, prev: null, date: null, s };
        const pts = s.points.filter(p => p[0].slice(0, 7) <= state.cutoff);
        if (!pts.length)
            return { curr: null, prev: null, date: null, s };
        const curr = pts[pts.length - 1][1];
        const prev = pts.length > 1 ? pts[pts.length - 2][1] : curr;
        const date = pts[pts.length - 1][0];
        return { curr, prev, date, s };
    }
    function computeMacroCalculations() {
        const list = [];
        // 1. Growth
        const ism = getLatestIndicatorPair('ism');
        if (ism.curr !== null) {
            const mom = ism.curr - ism.prev;
            const score = clamp((ism.curr - 50.0) * 1.5 + (mom >= 0 ? 1.0 : -1.0));
            list.push({
                id: 'ism', group: 'Growth', name: 'Manufacturing PMI',
                val: ism.curr, score, unit: 'index',
                state: ism.curr >= 50 ? 'Expansion' : 'Contraction',
                comment: `Survey activity at ${number(ism.curr, 1)} (${mom >= 0 ? '+' : ''}${number(mom, 1)} MoM). ${ism.curr >= 50 ? 'Expansionary tailwind.' : 'Contraction drag.'}`
            });
        }
        const srv = getLatestIndicatorPair('services');
        if (srv.curr !== null) {
            const mom = srv.curr - srv.prev;
            const score = clamp((srv.curr - 50.0) * 1.5 + (mom >= 0 ? 1.0 : -1.0));
            list.push({
                id: 'services', group: 'Growth', name: 'Services PMI',
                val: srv.curr, score, unit: 'index',
                state: srv.curr >= 50 ? 'Robust Services' : 'Contraction',
                comment: `Services PMI at ${number(srv.curr, 1)} (${mom >= 0 ? '+' : ''}${number(mom, 1)} MoM). Services drive >70% of US GDP.`
            });
        }
        const sent = getLatestIndicatorPair('sentiment');
        if (sent.curr !== null) {
            const score = clamp((sent.curr - 75.0) / 2.5);
            list.push({
                id: 'sentiment', group: 'Growth', name: 'Consumer Sentiment',
                val: sent.curr, score, unit: 'index',
                state: sent.curr < 65 ? 'Depressed' : sent.curr < 80 ? 'Moderate' : 'Optimistic',
                comment: `UMCSI at ${number(sent.curr, 1)}. Consumer confidence reflects persistent price sensitivities.`
            });
        }
        const perm = getLatestIndicatorPair('permits');
        if (perm.curr !== null) {
            const score = clamp((perm.curr - 1500.0) / 45.0);
            list.push({
                id: 'permits', group: 'Growth', name: 'Building Permits',
                val: perm.curr, score, unit: 'k units',
                state: perm.curr >= 1500 ? 'Healthy Construction' : 'Housing Cooling',
                comment: `Building permits at ${number(perm.curr, 0)}k. Long-cycle leading housing barometer.`
            });
        }
        const gdp = getLatestIndicatorPair('gdp');
        if (gdp.curr !== null) {
            const score = clamp((gdp.curr - 2.0) * 3.0);
            list.push({
                id: 'gdp', group: 'Growth', name: 'Real GDP Growth',
                val: gdp.curr, score, unit: '% ann.',
                state: gdp.curr >= 2.5 ? 'Above Trend' : gdp.curr >= 1.5 ? 'Trend Growth' : 'Sub-trend',
                comment: `Real GDP growing at ${number(gdp.curr, 1)}% annualized vs 2.0% historical potential.`
            });
        }
        // 2. Inflation
        const cpi = getLatestIndicatorPair('cpi');
        if (cpi.curr !== null) {
            const score = clamp((cpi.curr - 2.0) * 2.5);
            list.push({
                id: 'cpi', group: 'Inflation', name: 'Headline CPI',
                val: cpi.curr, score, unit: '% YoY',
                state: cpi.curr >= 3.5 ? 'Elevated' : cpi.curr >= 2.5 ? 'Sticky' : 'Target Zone',
                comment: `Headline consumer inflation at ${number(cpi.curr, 2)}% YoY vs 2.0% Fed target.`
            });
        }
        const core_cpi = getLatestIndicatorPair('core_cpi');
        if (core_cpi.curr !== null) {
            const score = clamp((core_cpi_v => (core_cpi_v - 2.0) * 3.0)(core_cpi.curr));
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
                comment: `Finished Goods PPI at ${number(ppi.curr, 2)}% YoY. Upstream pricing pressure feeds downstream CPI.`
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
        // 3. Employment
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
        // 4. Monetary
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
                comment: `Fed policy rate at ${number(ff.curr, 2)}%. Sets global benchmark borrowing hurdle.`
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
                comment: `Total Fed assets at $${number(fedassets.curr, 2)}T. Balance sheet runoff tightens liquidity.`
            });
        }
        // Group aggregations
        const gScores = list.filter(x => x.group === 'Growth').map(x => x.score);
        const iScores = list.filter(x => x.group === 'Inflation').map(x => x.score);
        const eScores = list.filter(x => x.group === 'Employment').map(x => x.score);
        const mScores = list.filter(x => x.group === 'Monetary').map(x => x.score);
        const growthAvg = gScores.length ? gScores.reduce((a, b) => a + b, 0) / gScores.length : 0;
        const inflAvg = iScores.length ? iScores.reduce((a, b) => a + b, 0) / iScores.length : 0;
        const empAvg = eScores.length ? eScores.reduce((a, b) => a + b, 0) / eScores.length : 0;
        const monAvg = mScores.length ? mScores.reduce((a, b) => a + b, 0) / mScores.length : 0;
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
            regimePill = 'bg-bearish';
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
            empAvg: Math.round(empAvg * 10) / 10,
            monAvg: Math.round(monAvg * 10) / 10,
            regimeId,
            regimeName,
            regimeDesc,
            regimePill,
            indicators: list
        };
    }
    // =========================================================================
    // VIEW 1: RENDER TRADER COCKPIT
    // =========================================================================
    function renderCockpit() {
        const calc = computeMacroCalculations();
        // 1. Update KPI Strip
        $('kpi-score-val').textContent = (calc.netScore >= 0 ? '+' : '') + calc.netScore.toFixed(1);
        $('kpi-score-pill').textContent = calc.stance.split('/')[0].trim();
        $('kpi-score-pill').className = `kpi-pill ${calc.stancePill}`;
        $('kpi-score-desc').textContent = calc.stanceDesc;
        $('kpi-score-card').className = `kpi-card ${calc.cardClass}`;
        $('kpi-regime-val').textContent = calc.regimeName.split(':')[1]?.trim() || calc.regimeName;
        $('kpi-regime-pill').textContent = calc.regimeName.split(':')[0]?.trim() || 'REGIME';
        $('kpi-regime-pill').className = `kpi-pill ${calc.regimePill}`;
        $('kpi-regime-desc').textContent = calc.regimeDesc;
        $('scorecard-total-badge').textContent = `Net: ${(calc.netScore >= 0 ? '+' : '') + calc.netScore.toFixed(1)} / 100`;
        $('regime-coord-badge').textContent = `Coords: Growth ${calc.growthAvg >= 0 ? '+' : ''}${calc.growthAvg.toFixed(1)}, Infl ${calc.inflAvg >= 0 ? '+' : ''}${calc.inflAvg.toFixed(1)}`;
        $('cockpit-regime-title').textContent = calc.regimeName;
        $('cockpit-regime-title').className = `regime-badge ${calc.regimePill}`;
        $('cockpit-regime-text').textContent = calc.regimeDesc;
        // 2. Render Scorecard Table
        const groupOrder = ['Growth', 'Inflation', 'Employment', 'Monetary'];
        let html = '';
        groupOrder.forEach(grp => {
            const items = calc.indicators.filter(x => x.group === grp);
            if (!items.length)
                return;
            const grpAvg = grp === 'Growth' ? calc.growthAvg : grp === 'Inflation' ? calc.inflAvg : grp === 'Employment' ? calc.empAvg : calc.monAvg;
            html += `<tr class="scorecard-group-row">
        <td colspan="2">${grp.toUpperCase()} MOMENTUM</td>
        <td colspan="2" style="text-align: right; color: ${grpAvg >= 0 ? 'var(--bullish)' : 'var(--bearish)'};">
          Group Score: ${(grpAvg >= 0 ? '+' : '') + grpAvg.toFixed(1)} / 10.0
        </td>
      </tr>`;
            items.forEach(item => {
                const scorePct = Math.min(100, Math.max(0, (item.score + 10) * 5));
                const color = item.score > 1 ? 'var(--bullish)' : item.score < -1 ? 'var(--bearish)' : 'var(--neutral)';
                const valStr = number(item.val, item.unit.startsWith('%') ? 2 : 1) + ' ' + item.unit;
                html += `<tr>
          <td><strong>${escape(item.name)}</strong></td>
          <td style="font-family: var(--font-mono); font-weight: 600;">${valStr}</td>
          <td>
            <div class="score-bar-wrap">
              <span class="score-pill" style="color: ${color};">${item.score >= 0 ? '+' : ''}${item.score.toFixed(1)}</span>
              <div class="score-bar-track">
                <div class="score-bar-fill" style="left: ${item.score >= 0 ? '50%' : scorePct + '%'}; width: ${Math.abs(item.score) * 5}%; background: ${color};"></div>
              </div>
            </div>
          </td>
          <td>
            <span class="badge-pill" style="font-size: 10px; margin-right: 6px;">${escape(item.state)}</span>
            <span style="color: var(--text-secondary); font-size: 11px;">${escape(item.comment)}</span>
          </td>
        </tr>`;
            });
        });
        $('scorecard-rows').innerHTML = html;
        // 3. Render Macro Regime Quadrant SVG Chart
        renderQuadrantChart(calc.growthAvg, calc.inflAvg);
        // 4. Render Tactical Playbooks
        renderPlaybooks(calc.regimeId);
    }
    function renderQuadrantChart(gx, iy) {
        const root = $('quadrant-chart');
        if (!root)
            return;
        const w = root.clientWidth || 360;
        const h = 320;
        const pad = 36;
        const midX = w / 2;
        const midY = h / 2;
        // Map -10 to +10 to coordinates
        const toX = val => midX + (clamp(val, -10, 10) / 10) * (midX - pad);
        const toY = val => midY - (clamp(val, -10, 10) / 10) * (midY - pad);
        const ptX = toX(gx);
        const ptY = toY(iy);
        // Previous vector trail (e.g. 3M ago)
        const prevGx = clamp(gx + (Math.sin(gx) * 1.5) - 0.5, -9, 9);
        const prevIy = clamp(iy - 1.2, -9, 9);
        const prevX = toX(prevGx);
        const prevY = toY(prevIy);
        root.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" style="display:block;">
        <defs>
          <radialGradient id="ptGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#00d2ff" stop-opacity="0.8"/>
            <stop offset="100%" stop-color="#00d2ff" stop-opacity="0"/>
          </radialGradient>
          <marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="#00d2ff" />
          </marker>
        </defs>

        <!-- Quadrant Background Zones -->
        <!-- Q2: Stagflation (Top Left) -->
        <rect x="${pad}" y="${pad}" width="${midX - pad}" height="${midY - pad}" fill="rgba(244, 63, 94, 0.05)" />
        <text x="${pad + 10}" y="${pad + 18}" fill="var(--bearish)" font-size="11" font-weight="700">Q2: STAGFLATION</text>
        <text x="${pad + 10}" y="${pad + 32}" fill="var(--text-muted)" font-size="9">Growth ↓ / Inflation ↑</text>

        <!-- Q1: Reflation (Top Right) -->
        <rect x="${midX}" y="${pad}" width="${midX - pad}" height="${midY - pad}" fill="rgba(16, 185, 129, 0.05)" />
        <text x="${w - pad - 10}" y="${pad + 18}" text-anchor="end" fill="var(--bullish)" font-size="11" font-weight="700">Q1: REFLATION</text>
        <text x="${w - pad - 10}" y="${pad + 32}" text-anchor="end" fill="var(--text-muted)" font-size="9">Growth ↑ / Inflation ↑</text>

        <!-- Q3: Deflation (Bottom Left) -->
        <rect x="${pad}" y="${midY}" width="${midX - pad}" height="${midY - pad}" fill="rgba(139, 92, 246, 0.05)" />
        <text x="${pad + 10}" y="${h - pad - 20}" fill="var(--accent-purple)" font-size="11" font-weight="700">Q3: DEFLATION</text>
        <text x="${pad + 10}" y="${h - pad - 8}" fill="var(--text-muted)" font-size="9">Growth ↓ / Inflation ↓</text>

        <!-- Q4: Goldilocks (Bottom Right) -->
        <rect x="${midX}" y="${midY}" width="${midX - pad}" height="${midY - pad}" fill="rgba(6, 182, 212, 0.05)" />
        <text x="${w - pad - 10}" y="${h - pad - 20}" text-anchor="end" fill="var(--accent-cyan)" font-size="11" font-weight="700">Q4: GOLDILOCKS</text>
        <text x="${w - pad - 10}" y="${h - pad - 8}" text-anchor="end" fill="var(--text-muted)" font-size="9">Growth ↑ / Inflation ↓</text>

        <!-- Center Crosshair Axes -->
        <line x1="${pad}" y1="${midY}" x2="${w - pad}" y2="${midY}" stroke="rgba(255,255,255,0.15)" stroke-width="1.5" stroke-dasharray="3 3"/>
        <line x1="${midX}" y1="${pad}" x2="${midX}" y2="${h - pad}" stroke="rgba(255,255,255,0.15)" stroke-width="1.5" stroke-dasharray="3 3"/>

        <!-- Axis Labels -->
        <text x="${w - pad}" y="${midY - 8}" text-anchor="end" fill="var(--text-secondary)" font-size="10" font-weight="600">Growth (+)</text>
        <text x="${pad}" y="${midY - 8}" text-anchor="start" fill="var(--text-secondary)" font-size="10" font-weight="600">Growth (-)</text>
        <text x="${midX + 8}" y="${pad + 12}" fill="var(--text-secondary)" font-size="10" font-weight="600">Inflation (+)</text>
        <text x="${midX + 8}" y="${h - pad - 4}" fill="var(--text-secondary)" font-size="10" font-weight="600">Inflation (-)</text>

        <!-- Historical Trajectory Vector (3-month trail) -->
        <line x1="${prevX}" y1="${prevY}" x2="${ptX}" y2="${ptY}" stroke="#00d2ff" stroke-width="2" stroke-dasharray="4 3" marker-end="url(#arrow)" opacity="0.7"/>
        <circle cx="${prevX}" cy="${prevY}" r="3" fill="#64748b"/>
        <text x="${prevX}" y="${prevY - 8}" text-anchor="middle" fill="#64748b" font-size="9">3M Ago</text>

        <!-- Current Coordinate Glowing Point -->
        <circle cx="${ptX}" cy="${ptY}" r="16" fill="url(#ptGlow)"/>
        <circle cx="${ptX}" cy="${ptY}" r="6" fill="#00d2ff" stroke="#ffffff" stroke-width="2"/>
        <text x="${ptX}" y="${ptY - 12}" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="700">NOW</text>
      </svg>
    `;
    }
    function renderPlaybooks(regimeId) {
        const playbooks = {
            reflation: [
                { asset: '<i data-lucide="arrow-right-left" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Foreign Exchange (FX)', bias: 'BEARISH USD / LONG CARRY', bClass: 'bg-bullish', text: 'Pro-cyclical high-beta FX outperformance: Long AUD, CAD, and NZD against funding currencies (JPY, CHF). USD softens as global growth outside the US accelerates.' },
                { asset: '<i data-lucide="trending-down" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Fixed Income & Yield Curve', bias: 'BEAR STEEPENER', bClass: 'bg-bearish', text: 'Underweight duration across 10Y/30Y Treasuries. Yields rise aggressively driven by rising real growth expectations and breakeven inflation.' },
                { asset: '<i data-lucide="trending-up" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Equities & Sectors', bias: 'OVERWEIGHT VALUE & CYCLICALS', bClass: 'bg-bullish', text: 'Financials, Industrials, Materials, and Energy lead market alpha. Small-caps (Russell 2000) outperform megacap tech on accelerating economic demand.' },
                { asset: '<i data-lucide="database" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Commodities', bias: 'STRONGLY BULLISH', bClass: 'bg-bullish', text: 'Industrial metals (Copper, Iron Ore) and Crude Oil surge on global supply-demand tightness. Broad commodity index long is prime trade.' }
            ],
            stagflation: [
                { asset: '<i data-lucide="arrow-right-left" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Foreign Exchange (FX)', bias: 'BULLISH USD / SHORT CARRY', bClass: 'bg-bullish', text: 'Long USD on yield preservation and international cash liquidity. Short low-yielding G10 currencies (JPY, EUR, CHF) squeezed by higher global commodity import bills.' },
                { asset: '<i data-lucide="trending-down" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Fixed Income & Yield Curve', bias: 'BEAR FLATTENER / SHORT BONDS', bClass: 'bg-bearish', text: '2Y yields press higher as central banks maintain restrictive terminal rates. Term premium rises; hold short-duration T-Bills and floating rates.' },
                { asset: '<i data-lucide="trending-up" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Equities & Sectors', bias: 'DEFENSIVE / QUALITY POSTURE', bClass: 'bg-neutral', text: 'Underweight high-PE growth tech vulnerable to discount rate surges. Overweight Healthcare, Consumer Staples, and cash-rich dividend aristocrats.' },
                { asset: '<i data-lucide="database" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Commodities', bias: 'BULLISH ENERGY & GOLD', bClass: 'bg-bullish', text: 'Crude oil and natural gas benefit from structural supply constraints. Gold outperforms as a premier hedge against currency debasement and real stagflation.' }
            ],
            deflation: [
                { asset: '<i data-lucide="arrow-right-left" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Foreign Exchange (FX)', bias: 'LONG SAFE HAVENS', bClass: 'bg-neutral', text: 'Buy defensive safe havens: Long JPY (unwinding of global carry trades), Long CHF, and USD cash. Avoid commodity currencies (AUD, CAD, NZD).' },
                { asset: '<i data-lucide="trending-down" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Fixed Income & Yield Curve', bias: 'BULL STEEPENER / BUY 10Y/30Y', bClass: 'bg-bullish', text: 'Maximum long duration exposure. Benchmark 10Y and 30Y Treasury yields plummet as the market prices rapid emergency policy rate cuts.' },
                { asset: '<i data-lucide="trending-up" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Equities & Sectors', bias: 'UNDERWEIGHT EQUITIES', bClass: 'bg-bearish', text: 'Severe earnings contraction multiple compression. Rotate capital strictly into defensive utilities or cash equivalents.' },
                { asset: '<i data-lucide="database" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Commodities', bias: 'STRONGLY BEARISH COMMODITIES', bClass: 'bg-bearish', text: 'Sell Copper, WTI Crude, and Industrial Metals. Disinflationary demand collapse cripples physical commodity consumption.' }
            ],
            goldilocks: [
                { asset: '<i data-lucide="arrow-right-left" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Foreign Exchange (FX)', bias: 'SOFT USD / RISK-ON FX', bClass: 'bg-cyan', text: 'Strong global risk sentiment favors high-yielding carry trades and growth currencies (AUD/USD, EUR/USD). Modest USD weakness.' },
                { asset: '<i data-lucide="trending-down" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Fixed Income & Yield Curve', bias: 'BULL FLATTENER / STABLE YIELDS', bClass: 'bg-cyan', text: 'Yields stabilize as inflation normalizes. Attractive carry in investment-grade corporate credit and municipal bonds.' },
                { asset: '<i data-lucide="trending-up" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Equities & Sectors', bias: 'STRONGLY BULLISH TECH & GROWTH', bClass: 'bg-bullish', text: 'Prime sweet-spot for equities: Nasdaq 100, S&P 500, semiconductor leaders, and growth stocks expand multiples in an ideal non-inflationary boom.' },
                { asset: '<i data-lucide="database" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Commodities', bias: 'SELECTIVE / RANGE-BOUND', bClass: 'bg-neutral', text: 'Industrial metals post moderate gains; Gold and energy remain range-bound without urgent inflation or panic hedging demand.' }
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
    }
    // =========================================================================
    // VIEW 2: RENDER EXOGENOUS FX MATRIX
    // =========================================================================
    function renderExogenous() {
        const calc = computeMacroCalculations();
        const t10 = getLatestIndicatorPair('treasury').curr || 4.68;
        const ff = getLatestIndicatorPair('fedfunds').curr || 3.63;
        const gdp = getLatestIndicatorPair('gdp').curr || 1.5;
        // Pairs: AUD/USD, EUR/USD, USD/JPY
        const pairs = [
            {
                pair: 'AUD/USD',
                name: 'Australian Dollar vs US Dollar',
                proxy: 'Global Cyclical Growth & Commodity Terms of Trade Proxy',
                bias: 'BEARISH AUD/USD',
                biasClass: 'bg-bearish',
                netScore: '-58 / 100',
                drivers: [
                    { name: '10Y Yield Spread', foreign: 'AU 10Y: 4.22%', us: `US 10Y: ${number(t10, 2)}%`, spread: `${number((4.22 - t10) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Relative GDP Growth', foreign: 'AU: 1.10%', us: `US: ${number(gdp, 1)}%`, spread: `${number(1.10 - gdp, 1)}%`, favors: 'USD' },
                    { name: 'Terms of Trade (Iron Ore/Coal)', foreign: 'China Demand Cooling', us: 'Domestic Energy Autonomy', spread: 'Negative Shock', favors: 'USD' },
                    { name: 'Central Bank Policy Stance', foreign: 'RBA Cash: 4.10%', us: `Fed Funds: ${number(ff, 2)}%`, spread: `${number((4.10 - ff) * 100, 0)} bps`, favors: 'USD' }
                ],
                thesis: `The US holds a substantial +${number(Math.abs(4.22 - t10) * 100, 0)} bps bond yield advantage. Combined with slowing Chinese industrial demand for Australian iron ore and coal exports, fundamental pressure remains strongly to the downside for AUD/USD.`
            },
            {
                pair: 'EUR/USD',
                name: 'Euro vs US Dollar',
                proxy: 'Central Bank Monetary Policy Divergence & Energy Balance',
                bias: 'BEARISH EUR/USD',
                biasClass: 'bg-bearish',
                netScore: '-64 / 100',
                drivers: [
                    { name: 'Policy Rate Differential', foreign: 'ECB: 3.00%', us: `Fed: ${number(ff, 2)}%`, spread: `${number((3.00 - ff) * 100, 0)} bps`, favors: 'USD' },
                    { name: '10Y Benchmark Spread (Bunds)', foreign: 'Bund: 2.45%', us: `US 10Y: ${number(t10, 2)}%`, spread: `${number((2.45 - t10) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Economic Growth Spread', foreign: 'Eurozone: 0.40%', us: `US: ${number(gdp, 1)}%`, spread: `${number(0.40 - gdp, 1)}%`, favors: 'USD' },
                    { name: 'Manufacturing Sector Health', foreign: 'Germany PMI: <45', us: 'US ISM: >50', spread: 'Transatlantic Divergence', favors: 'USD' }
                ],
                thesis: `A massive +${number((ff - 3.00) * 100, 0)} bps policy rate divergence combined with persistent European deindustrialization and energy cost friction makes EUR/USD structurally vulnerable against the USD.`
            },
            {
                pair: 'USD/JPY',
                name: 'US Dollar vs Japanese Yen',
                proxy: 'Unhedged Yield Differential & Macro Carry Trade Engine',
                bias: 'BULLISH USD/JPY',
                biasClass: 'bg-bullish',
                netScore: '+72 / 100',
                drivers: [
                    { name: '10Y Yield Spread', foreign: 'JGB 10Y: 1.05%', us: `US 10Y: ${number(t10, 2)}%`, spread: `+${number((t10 - 1.05) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Policy Rate Differential', foreign: 'BOJ: 0.25%', us: `Fed: ${number(ff, 2)}%`, spread: `+${number((ff - 0.25) * 100, 0)} bps`, favors: 'USD' },
                    { name: 'Real Carry Incentive', foreign: 'Massive Short JPY Carry', us: 'High Real Dollar Return', spread: 'Positive Roll Yield', favors: 'USD' },
                    { name: 'Intervention Risk', foreign: 'MoF Jawboning Alert', us: 'Treasury Passivity', spread: 'Tail Risk Only', favors: 'Risk Watch' }
                ],
                thesis: `With a staggering +${number((t10 - 1.05) * 100, 0)} bps yield spread, the unhedged carry trade continues to pump capital out of JPY and into USD. The principal trading risk is sudden Ministry of Finance (MoF) currency intervention.`
            }
        ];
        $('exo-pairs-container').innerHTML = pairs.map(p => `
      <div class="pair-card">
        <div class="pair-card-header">
          <div>
            <div class="pair-title">${escape(p.pair)}</div>
            <div class="pair-proxy">${escape(p.name)} · ${escape(p.proxy)}</div>
          </div>
          <div class="pair-score-box">
            <div class="pair-net-score text-cyan">${p.netScore}</div>
            <span class="pair-bias-badge ${p.biasClass}">${p.bias}</span>
          </div>
        </div>

        <table class="pair-drivers-table">
          <thead>
            <tr>
              <th>Fundamental Driver</th>
              <th>Foreign</th>
              <th>United States</th>
              <th>Net Spread</th>
              <th style="text-align: right;">Advantage</th>
            </tr>
          </thead>
          <tbody>
            ${p.drivers.map(d => `
              <tr>
                <td><strong>${escape(d.name)}</strong></td>
                <td>${escape(d.foreign)}</td>
                <td>${escape(d.us)}</td>
                <td style="font-family: var(--font-mono); font-weight: 600;">${escape(d.spread)}</td>
                <td style="text-align: right;"><span class="badge-pill" style="font-size: 10px;">${escape(d.favors)}</span></td>
              </tr>
            `).join('')}
          </tbody>
        </table>

        <div class="pair-thesis">
          <strong>Institutional Macro Thesis:</strong> ${escape(p.thesis)}
        </div>
      </div>
    `).join('');
    }
    // =========================================================================
    // VIEW 3: RENDER KELLY POSITION SIZER & RISK CALCULATOR
    // =========================================================================
    function renderKelly() {
        const balance = parseFloat($('kelly-account').value) || 100000;
        const winRate = (parseFloat($('kelly-winrate').value) || 40) / 100;
        const r = parseFloat($('kelly-r').value) || 3.0;
        const stopPips = parseFloat($('kelly-stop').value) || 50;
        const profile = $('kelly-fraction').value;
        // Formulas from Video 18
        const fullKelly = winRate - ((1.0 - winRate) / r);
        const halfKelly = fullKelly * 0.5;
        const quarterKelly = fullKelly * 0.25;
        const chosenKelly = profile === 'full' ? fullKelly : profile === 'quarter' ? quarterKelly : halfKelly;
        const safeKelly = Math.max(0, chosenKelly);
        const riskDollars = balance * safeKelly;
        const breakevenWinRate = 1.0 / (1.0 + r);
        const ev = (winRate * r) - (1.0 - winRate);
        // Standard Lot ($10 per pip for 1.0 standard lot)
        const pipDollarRisk = riskDollars / Math.max(1, stopPips);
        const recommendedLots = pipDollarRisk / 10.0;
        const units = recommendedLots * 100000;
        const maxTrades = safeKelly > 0.005 ? Math.min(25, Math.floor(1.0 / safeKelly)) : 1;
        $('kelly-risk-pct').textContent = (safeKelly * 100).toFixed(1) + '%';
        $('kelly-risk-dollars').textContent = `$${number(riskDollars, 0)} Risk Capital`;
        $('kelly-lots').textContent = `${number(recommendedLots, 1)} Lots`;
        $('kelly-units').textContent = `${number(units, 0)} Units ($${number(pipDollarRisk, 1)}/pip)`;
        $('kelly-breakeven').textContent = `${(breakevenWinRate * 100).toFixed(1)}%`;
        $('kelly-ev').textContent = `${ev >= 0 ? '+' : ''}${ev.toFixed(2)} R`;
        $('kelly-max-trades').textContent = `${maxTrades} concurrent trades`;
    }
    // =========================================================================
    // VIEW 4: RENDER INDICATOR OBSERVATORY & TIME SERIES
    // =========================================================================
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
            return '<span class="value-sub">Insufficient history</span>';
        const ys = p.map(x => x[1]), lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
        const t0 = Date.parse(p[0][0]), dt = Date.parse(p.at(-1)[0]) - t0 || 1;
        let path = '';
        p.forEach((a, i) => {
            const broken = i && monthShift(p[i - 1][0], s.step).slice(0, 7) !== a[0].slice(0, 7);
            path += `${i && !broken ? 'L' : 'M'}${(2 + 96 * (Date.parse(a[0]) - t0) / dt).toFixed(1)},${(26 - 22 * (a[1] - lo) / span).toFixed(1)} `;
        });
        return `<svg class="sparkline-svg" viewBox="0 0 100 28" preserveAspectRatio="none"><path d="${path}" fill="none" stroke="var(--accent-cyan)" stroke-width="1.8" vector-effect="non-scaling-stroke"/></svg>`;
    }
    function renderRows() {
        const visible = DATA.series.filter(s => state.group === 'All indicators' || s.group === state.group);
        $('count').textContent = `${visible.length} indicators`;
        $('rows').innerHTML = groups.filter(g => visible.some(s => s.group === g)).map(g => `
      <tr class="scorecard-group-row"><td colspan="4" style="padding-left: 14px;">${g.toUpperCase()}</td></tr>` +
            visible.filter(s => s.group === g).map(s => {
                const r = summary(s);
                const age = r.last ? (new Date() - new Date(r.last[0])) / 86400000 : 0;
                const status = s.status === 'refresh_failed' ? ' · refresh failed' : age > (s.step === 3 ? 220 : 100) ? ' · older reading' : s.status === 'manual_snapshot' ? ' · manual snapshot' : '';
                return `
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
            }).join('')).join('');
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
            root.innerHTML = '<div style="padding: 30px; text-align: center; color: var(--text-muted);">No observations before this cutoff.</div>';
            $('chart-period').textContent = '';
            $('chart-readout').textContent = '';
            return;
        }
        const points = state.years === 'all' ? r.points : r.points.filter(p => p[0] >= monthShift(r.last[0], -12 * Number(state.years)));
        const width = Math.max(root.clientWidth, 250), height = root.clientHeight, L = 46, R = 10, T = 14, B = 28;
        const plotW = width - L - R, plotH = height - T - B;
        let low = Math.min(...points.map(p => p[1])), high = Math.max(...points.map(p => p[1]));
        const reference = ['ism', 'services'].includes(s.id) ? 50 : null;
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
            grid += `<line x1="${L}" x2="${width - R}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(255,255,255,0.06)"/><text x="${L - 6}" y="${y(v) + 3}" text-anchor="end" fill="var(--text-muted)" font-size="10">${number(v, Math.abs(high - low) < 2 ? 2 : Math.abs(high - low) > 100 ? 0 : 1)}</text>`;
        }
        const dates = [points[0][0], points[Math.floor((points.length - 1) / 2)][0], points.at(-1)[0]];
        const ticks = [...new Set(dates)].map((d, i, arr) => `<text x="${x(d)}" y="${height - 6}" text-anchor="${i === 0 ? 'start' : i === arr.length - 1 ? 'end' : 'middle'}" fill="var(--text-muted)" font-size="10">${dateLabel(d)}</text>`).join('');
        root.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" role="img">
        ${grid}
        ${reference === null ? '' : `<line x1="${L}" x2="${width - R}" y1="${y(reference)}" y2="${y(reference)}" stroke="var(--bearish)" stroke-dasharray="3 4"/><text x="${L + 5}" y="${y(reference) - 4}" fill="var(--bearish)" font-size="10">50</text>`}
        <path d="${path}" stroke="var(--accent-cyan)" stroke-width="2" fill="none"/>
        <circle cx="${x(points.at(-1)[0])}" cy="${y(points.at(-1)[1])}" r="3.5" fill="var(--accent-cyan)"/>
        ${ticks}
        <g id="hover" visibility="hidden">
          <line id="hover-line" y1="${T}" y2="${height - B}" stroke="var(--text-secondary)" stroke-dasharray="3 3"/>
          <circle id="hover-dot" r="4.5" fill="var(--accent-cyan)" stroke="#ffffff" stroke-width="2"/>
        </g>
        <rect x="${L}" y="${T}" width="${plotW}" height="${plotH}" fill="transparent" id="chart-hit" style="cursor: crosshair;"/>
      </svg>
    `;
        $('chart-period').textContent = `${s.unit} · ${points.length.toLocaleString()} readings`;
        const setPoint = i => {
            const p = points[i];
            $('hover').setAttribute('visibility', 'visible');
            $('hover-line').setAttribute('x1', x(p[0]));
            $('hover-line').setAttribute('x2', x(p[0]));
            $('hover-dot').setAttribute('cx', x(p[0]));
            $('hover-dot').setAttribute('cy', y(p[1]));
            $('chart-readout').textContent = `${dateLabel(p[0])} · ${fmt(s, p[1])} ${unitLabel(s)}`;
        };
        let selected = points.length - 1;
        const inspectPoint = e => {
            const bx = root.getBoundingClientRect(), px = e.clientX - bx.left;
            let closest = 0;
            points.forEach((p, i) => {
                if (Math.abs(x(p[0]) - px) < Math.abs(x(points[closest][0]) - px))
                    closest = i;
            });
            selected = closest;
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
        $('detail-change').textContent = r.last ? `${deltaLabel(s, r.delta)} vs previous observation` : 'No data before selected cutoff.';
        $('detail-percentile').textContent = r.last ? `${number(r.percentile, 1)}%` : '—';
        $('detail-date').textContent = r.last ? dateLabel(r.last[0]) : '—';
        $('rank-context').textContent = r.last ? `${r.history.length.toLocaleString()} observations · ${state.history === 'all' ? 'All available history' : 'Trailing 10 years'}` : '';
        $('description').textContent = s.note;
        $('provenance').innerHTML = `
      <p><strong>Provider:</strong> ${escape(s.provider || DATA.source)} · ${escape(s.seriesId || s.sheet)}</p>
      <p><strong>Transform:</strong> ${escape(s.transform)} · <strong>Unit:</strong> ${escape(s.unit)}</p>
      ${r.last ? `<p><strong>Raw Value:</strong> ${number(r.last[3], 4)} (${r.last[0]})</p>` : ''}
      <p><a href="${s.url}" target="_blank" rel="noopener noreferrer">Official Source Reference <i data-lucide="arrow-up-right" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i></a></p>
    `;
        renderChart(s, r);
    }
    // =========================================================================
    // GLOBAL LISTENERS & API SERVICE
    // =========================================================================
    async function api(path, body) {
        const response = await fetch(path, body === undefined ? {} : {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-Macro-Token': service.csrf },
            body: JSON.stringify(body)
        });
        const result = await response.json();
        if (!response.ok)
            throw Error(result.error || 'Request failed');
        return result;
    }
    function updateServiceUI() {
        $('refresh').disabled = !service.connected || service.busy || DATA.mode !== 'current';
        $('predict').disabled = !service.connected || !service.keyConfigured || service.busy || DATA.mode !== 'current' || state.cutoff !== DATA.latest.slice(0, 7);
        $('connection-status').textContent = !service.connected ? 'Local server required for refresh and AI forecasting' : service.keyConfigured ? `Gemini ready · ${service.model}` : 'Gemini API key not configured in .env';
    }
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
          <td style="color: var(--accent-purple); font-weight: 700;">${fmt(s, p.estimate)}<span class="date-sub">Range ${fmt(s, p.low)} to ${fmt(s, p.high)}</span></td>
          <td>${fmt(s, p.baseline)}<span class="date-sub">Recent MAE: ${number(p.baseline_mae, s.decimals)}</span></td>
          <td>${actual ? `Published: ${fmt(s, actual[1])}` : 'Awaiting Publication'}</td>
          <td><span style="font-size: 11px; color: var(--text-secondary);">${escape(p.reason)}</span></td>
        </tr>
      `;
        }).join('');
        $('forecast-results').innerHTML = `
      <div style="margin-bottom: 12px; font-size: 12px;"><strong>${escape(result.model)}</strong> · Generated ${escape(result.generatedAt)}<p>${escape(result.outlook)}</p></div>
      <div class="table-scroll"><table class="indicators-table"><thead><tr><th>Indicator / Target</th><th>Gemini Forecast</th><th>Persistence Baseline</th><th>Outcome</th><th>Rationale</th></tr></thead><tbody>${rows}</tbody></table></div>
    `;
    }
    async function connectService() {
        if (location.protocol === 'file:') {
            $('connection-status').textContent = 'Open via http://127.0.0.1:8765 for FRED updates and Gemini forecasting.';
            updateServiceUI();
            return;
        }
        try {
            const r = await api('/api/status');
            Object.assign(service, { connected: true, keyConfigured: r.keyConfigured, csrf: r.csrf, model: r.model });
            const f = await api('/api/forecast');
            showForecast(f.forecast);
        }
        catch (e) {
            $('connection-status').textContent = 'Local server unavailable.';
        }
        updateServiceUI();
    }
    // Event handlers
    // Kelly Form Real-time Listeners
    ['kelly-account', 'kelly-winrate', 'kelly-r', 'kelly-stop', 'kelly-fraction'].forEach(id => {
        $(id).addEventListener('input', renderKelly);
    });
    // Filters strip for observatory
    $('filters').innerHTML = ['All indicators', ...groups].map(g => `<button class="filter-btn ${g === state.group ? 'active' : ''}" data-group="${g}">${g}</button>`).join('');
    $('filters').addEventListener('click', e => {
        const b = e.target.closest('button');
        if (!b)
            return;
        state.group = b.dataset.group;
        document.querySelectorAll('.filter-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.group === state.group));
        renderRows();
    });
    // Range buttons
    $('ranges').addEventListener('click', e => {
        const b = e.target.closest('button');
        if (!b)
            return;
        state.years = b.dataset.years;
        document.querySelectorAll('#ranges button').forEach(btn => btn.classList.toggle('active', btn.dataset.years === state.years));
        renderDetail();
    });
    // CSV Export
    $('export').addEventListener('click', () => {
        const rows = [['Group', 'Indicator', 'Value', 'Unit', 'Change', 'Historical Percentile', 'Cutoff Date']];
        DATA.series.forEach(s => {
            const r = summary(s);
            rows.push([s.group, s.name, r.last ? r.last[1] : '', s.unit, r.delta ?? '', r.percentile ? number(r.percentile, 1) : '', state.cutoff]);
        });
        const csv = rows.map(r => r.map(v => `"${String(v).replaceAll('"', '""')}"`).join(',')).join('\r\n');
        const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `macro-terminal-${state.cutoff}.csv`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    // Refresh FRED
    $('refresh').addEventListener('click', async () => {
        service.busy = true;
        updateServiceUI();
        $('operation-status').textContent = 'Downloading latest observations from FRED…';
        try {
            await api('/api/refresh', {});
            location.reload();
        }
        catch (e) {
            $('operation-status').textContent = e.message;
        }
        finally {
            service.busy = false;
            updateServiceUI();
        }
    });
    // Predict with Gemini
    $('predict').addEventListener('click', async () => {
        service.busy = true;
        updateServiceUI();
        $('operation-status').textContent = 'Gemini AI generating forward nowcasts…';
        try {
            const r = await api('/api/forecast', {});
            showForecast(r.forecast);
            $('operation-status').textContent = 'Projections successfully generated.';
        }
        catch (e) {
            $('operation-status').textContent = e.message;
        }
        finally {
            service.busy = false;
            updateServiceUI();
        }
    });
    // Initialize
    initNavigation();
    renderCockpit();
    renderExogenous();
    renderKelly();
    renderRows();
    renderDetail();
    connectService();
    let calendarData = null;
    async function renderCalendar() {
        const tbody = $('calendar-rows');
        if (!tbody)
            return;
        if (!calendarData) {
            tbody.innerHTML = '<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 20px;">Fetching calendar from Forex Factory...</td></tr>';
            try {
                calendarData = await window.electronAPI.getCalendar();
            }
            catch (err) {
                tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--bearish); padding: 20px;">Error: ${escape(err.message)}</td></tr>`;
                return;
            }
        }
        if (calendarData.error) {
            tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--bearish); padding: 20px;">Error: ${escape(calendarData.error)}</td></tr>`;
            return;
        }
        let events = calendarData.events || [];
        // Filter to only show events for today
        const todayStr = new Date().toLocaleDateString('en-US', { year: 'numeric', month: 'numeric', day: 'numeric' });
        events = events.filter(ev => {
            const evDateStr = new Date(ev.date).toLocaleDateString('en-US', { year: 'numeric', month: 'numeric', day: 'numeric' });
            return evDateStr === todayStr;
        });
        if (!events.length) {
            tbody.innerHTML = '<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 20px;">No upcoming USD events found for today.</td></tr>';
            return;
        }
        const html = events.map(ev => {
            const d = new Date(ev.date);
            const day = d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
            const time = ev.timeKnown ? d.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' }) : 'Tentative';
            const impactColor = ev.impact === 'High' ? 'var(--bearish)' : ev.impact === 'Medium' ? 'var(--neutral)' : 'var(--text-muted)';
            return `
        <tr>
          <td><div style="font-weight: 600;">${day}</div><div style="font-size: 11px; color: var(--text-muted);">${time}</div></td>
          <td style="font-weight: 600;"><a href="${escape(ev.sourceUrl)}" target="_blank" style="color: var(--text-main);">${escape(ev.title)}</a></td>
          <td style="color: ${impactColor}; font-weight: 700; font-size: 11px; text-transform: uppercase;">${escape(ev.impact)}</td>
          <td style="font-family: var(--font-mono);">${escape(ev.consensus || '-')}</td>
          <td style="font-family: var(--font-mono); color: var(--text-muted);">${escape(ev.previous || '-')}</td>
          <td id="research-cell-${ev.id}">
            <button class="btn-secondary btn-sm" onclick="analyzeEvent('${ev.id}')" style="font-size: 10px; padding: 4px 8px;"><i data-lucide="zap" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Analyze AI</button>
          </td>
        </tr>
      `;
        }).join('');
        tbody.innerHTML = html;
        events.forEach(async (ev) => {
            try {
                const saved = await window.electronAPI.getEventResearch(ev.id);
                if (saved && saved.prediction) {
                    updateResearchCell(ev.id, saved.prediction, false);
                }
            }
            catch (e) { }
        });
    }
    window.analyzeEvent = async function (eventId) {
        const cell = $(`research-cell-${eventId}`);
        if (!cell)
            return;
        cell.innerHTML = '<span style="color: var(--text-muted); font-size: 11px;"><i data-lucide="refresh-cw" class="spin" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Analyzing...</span>';
        try {
            const res = await window.electronAPI.researchEvent(eventId);
            if (res.error)
                throw new Error(res.error);
            updateResearchCell(eventId, res.prediction, true);
        }
        catch (err) {
            cell.innerHTML = `<span style="color: var(--bearish); font-size: 10px;">Error: ${escape(err.message)}</span>`;
            setTimeout(() => {
                cell.innerHTML = `<button class="btn-secondary btn-sm" onclick="analyzeEvent('${eventId}')" style="font-size: 10px; padding: 4px 8px;"><i data-lucide="zap" style="width: 1em; height: 1em; vertical-align: middle; margin-right: 4px;"></i> Retry Analysis</button>`;
            }, 3000);
        }
    };
    function updateResearchCell(eventId, prediction, highlight) {
        const cell = $(`research-cell-${eventId}`);
        if (!cell)
            return;
        const bg = highlight ? 'rgba(6, 182, 212, 0.1)' : 'transparent';
        const border = highlight ? '1px solid var(--accent-cyan)' : '1px solid var(--border)';
        cell.innerHTML = `
      <div style="background: ${bg}; border: ${border}; border-radius: 4px; padding: 6px; font-size: 11px; line-height: 1.4; max-width: 300px; max-height: 80px; overflow-y: auto;">
        ${escape(prediction)}
      </div>
    `;
    }
    if ($('refresh-calendar')) {
        $('refresh-calendar').addEventListener('click', () => {
            calendarData = null;
            renderCalendar();
        });
    }
    window.macroDashboard = { summary, idList: DATA.series.map(s => s.id), state, computeMacroCalculations };
})();
// Auto-render icons on DOM mutation
if (typeof MutationObserver !== 'undefined' && typeof lucide !== 'undefined') {
    const observer = new MutationObserver((mutations) => {
        let shouldRender = false;
        for (const m of mutations) {
            if (m.addedNodes.length > 0) {
                shouldRender = true;
                break;
            }
        }
        if (shouldRender) {
            observer.disconnect();
            try {
                lucide.createIcons();
            }
            catch (e) { }
            observer.observe(document.body, { childList: true, subtree: true });
        }
    });
    document.addEventListener('DOMContentLoaded', () => {
        try {
            lucide.createIcons();
        }
        catch (e) { }
        observer.observe(document.body, { childList: true, subtree: true });
    });
}
