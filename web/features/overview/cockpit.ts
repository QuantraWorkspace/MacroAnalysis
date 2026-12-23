import { $ } from '../../core/dom';
import { dateLabel, escape, number } from '../../core/format';
import { showToast } from '../../core/notifications';
import { sourceBadge, sourceHealth } from '../../core/sources';
import { state } from '../../core/state';
import { computeMacroCalculations, deltaLabel, scoreContribution, scoreRules, scoreWeights, summary } from '../macro/calculations';
import { renderDailyBriefing } from './briefing';
import { renderMarketContext } from './market';
import { biasLabel, playbookFor, renderPlaybooks } from './playbooks';
import { renderQuadrantChart } from './regime';
import { switchView } from '../../shell/navigation';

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
    const entry = regimePlaybook.find((card: any) => card.asset.includes(assetName));
    if (!entry) return;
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
  renderMarketContext();
  renderDailyBriefing();
}

function renderScorecardTable(calc: any) {
  const groupOrder = ['Growth', 'Inflation', 'Employment', 'Monetary'];
  let html = '';
  const q = state.scorecardSearch.trim().toLowerCase();

  groupOrder.forEach(grp => {
    if (state.scorecardGroup !== 'all' && state.scorecardGroup !== grp) return;

    let items = calc.indicators.filter((x: any) => x.group === grp);
    if (q) {
      items = items.filter((x: any) => x.name.toLowerCase().includes(q) || x.comment.toLowerCase().includes(q) || x.state.toLowerCase().includes(q));
    }
    if (!items.length) return;

    const grpAvg = grp === 'Growth' ? calc.growthAvg : grp === 'Inflation' ? calc.inflAvg : grp === 'Employment' ? calc.empAvg : calc.monAvg;

    html += `<tr class="scorecard-group-row">
      <td colspan="2">${grp.toUpperCase()} MOMENTUM</td>
      <td colspan="2" style="text-align: right; color: ${grpAvg >= 0 ? 'var(--bullish)' : 'var(--bearish)'};">
        Score: ${(grpAvg >= 0 ? '+' : '') + grpAvg.toFixed(1)} / 10.0
      </td>
    </tr>`;

    items.forEach((item: any) => {
      const source = DATA.series.find((s: any) => s.id === item.id);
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
            <div><dt>Formula</dt><dd>${escape((scoreRules as Record<string, any>)[item.id] || '—')} · clamped −10…+10</dd></div>
            <div><dt>USD contribution</dt><dd>${contribution >= 0 ? '+' : ''}${number(contribution, 2)} USD points · ${number((scoreWeights as Record<string, any>)[item.group] * 100, 0)}% group weight</dd></div>
            <div><dt>Insight</dt><dd>${escape(item.comment)}</dd></div>
            <div><dt>Source</dt><dd>${source ? sourceBadge(source) : '—'}</dd></div>
          </dl>
        </td>
      </tr>`;
    });
  });

  if (!html) {
    html = '<tr><td colspan="4" style="text-align: center; color: var(--text-muted); padding: var(--sp-5);">No matching drivers found.</td></tr>';
  }

  $('scorecard-rows').innerHTML = html;

  // Click row -> switch to Observatory & select indicator
  document.querySelectorAll('.scorecard-row-interactive').forEach(row => {
    row.addEventListener('click', () => {
      state.selected = (row as any).dataset.id;
      switchView('observatory');
    });
  });

  // The ▸ toggle expands the calculation under its row without opening the indicator.
  document.querySelectorAll('.sc-toggle').forEach(toggle => {
    toggle.addEventListener('click', event => {
      event.stopPropagation();
      const open = toggle.getAttribute('aria-expanded') !== 'true';
      toggle.setAttribute('aria-expanded', String(open));
      $(toggle.getAttribute('aria-controls') as string).hidden = !open;
    });
  });
}

function initCockpitControls() {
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
    $('scorecard-search').addEventListener('input', (e: any) => {
      state.scorecardSearch = e.target.value;
      const calc = computeMacroCalculations();
      renderScorecardTable(calc);
    });
  
    document.querySelectorAll('.scorecard-filter-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.scorecard-filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.scorecardGroup = (btn as any).dataset.grp;
        const calc = computeMacroCalculations();
        renderScorecardTable(calc);
      });
    });
  
    // Playbook Regime Switcher
    document.querySelectorAll('.regime-switch-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.regime-switch-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.playbookRegime = (btn as any).dataset.regime;
        const calc = computeMacroCalculations();
        renderPlaybooks(state.playbookRegime === 'actual' ? calc.regimeId : state.playbookRegime);
      });
    });
}

export { initCockpitControls, renderCockpit };
