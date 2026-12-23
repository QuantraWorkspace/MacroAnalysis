// @ts-nocheck
import { $ } from '../../core/dom';
import { dateLabel, escape, fmt, formatTimestamp, monthShift, number, unitLabel } from '../../core/format';
import { showToast } from '../../core/notifications';
import { sourceBadge, sourceHealth } from '../../core/sources';
import { groups, state } from '../../core/state';
import { deltaLabel, summary } from '../macro/calculations';
import { CHART_COLORS } from '../../core/config';
import { changeArrow } from '../../components/sparkline';

function spark(s, points) {
  const p = points.slice(-24);
  if (p.length < 2) return '<span class="value-sub">Insufficient data</span>';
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
    if (state.obsSortCol === 'name') comp = a.name.localeCompare(b.name);
    if (state.obsSortCol === 'val') comp = (sumA.last ? sumA.last[1] : 0) - (sumB.last ? sumB.last[1] : 0);
    if (state.obsSortCol === 'rank') comp = (sumA.percentile || 0) - (sumB.percentile || 0);
    return state.obsSortAsc ? comp : -comp;
  });

  $('count').textContent = `${visible.length} indicators`;

  let html = '';
  groups.filter(g => visible.some(s => s.group === g)).forEach(g => {
    html += `<tr class="scorecard-group-row"><td colspan="4" style="padding-left: var(--sp-4);">${g}</td></tr>`;
    visible.filter(s => s.group === g).forEach(s => {
      const r = summaries.get(s);
      const age = r.last ? (new Date() - new Date(r.last[0])) / 86400000 : 0;
      const status = s.status === 'refresh_failed' ? ' · refresh failed' : age > (s.step === 3 ? 220 : 100) ? ' · older reading' : s.status === 'manual_snapshot' ? ' · manual snapshot' : '';
      html += `
        <tr class="indicator-row ${s.id === state.selected ? 'selected' : ''}" data-id="${s.id}">
          <td>
            <button class="indicator-name-btn indicator-button" data-id="${s.id}">${escape(s.name)}</button>
            <span class="date-sub">${r.last ? dateLabel(r.last[0]) : 'No observation'}</span>${sourceHealth(s).state === 'good' ? '' : sourceBadge(s)}
          </td>
          <td>
            <span class="value-main">${r.last ? fmt(s, r.last[1]) : '—'}</span>
            <span class="value-sub">${r.last ? changeArrow(r.delta, String(deltaLabel(s, r.delta)).replace(/^[↑↓→]\s*/, '')) : ''}</span>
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
    html = '<tr><td colspan="4" style="text-align: center; color: var(--text-muted); padding: var(--sp-6);">No matching indicators found.</td></tr>';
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
    root.innerHTML = '<div style="padding: var(--sp-6); text-align: center; color: var(--text-muted);">No observations before this cutoff.</div>';
    $('chart-period').textContent = '';
    $('chart-readout').textContent = '';
    return;
  }
  const points = state.years === 'all' ? r.points : r.points.filter(p => p[0] >= monthShift(r.last[0], -12 * Number(state.years)));
  const width = Math.max(root.clientWidth, 280), height = root.clientHeight || 220, L = 46, R = 12, T = 14, B = 28;
  const plotW = width - L - R, plotH = height - T - B;
  let low = Math.min(...points.map(p => p[1])), high = Math.max(...points.map(p => p[1]));
  const reference = ['ism', 'services'].includes(s.id) ? 50 : ['cpi', 'core_cpi'].includes(s.id) ? 2.0 : null;
  if (reference !== null) { low = Math.min(low, reference); high = Math.max(high, reference); }
  const pad = (high - low || Math.abs(high) * 0.1 || 1) * 0.1;
  low -= pad; high += pad;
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
    grid += `<line x1="${L}" x2="${width - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--chart-grid)" stroke-dasharray="2 4"/><text x="${L - 6}" y="${y(v) + 3}" text-anchor="end" fill="var(--text-muted)" font-size="12" font-family="var(--font-mono)">${number(v, Math.abs(high - low) < 2 ? 2 : Math.abs(high - low) > 100 ? 0 : 1)}</text>`;
  }

  const dates = [points[0][0], points[Math.floor((points.length - 1) / 2)][0], points.at(-1)[0]];
  const ticks = [...new Set(dates)].map((d, i, arr) => `<text x="${x(d)}" y="${height - 6}" text-anchor="${i === 0 ? 'start' : i === arr.length - 1 ? 'end' : 'middle'}" fill="var(--text-muted)" font-size="12" font-family="var(--font-mono)">${dateLabel(d)}</text>`).join('');

  root.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" role="img" class="kchart">
      <defs><linearGradient id="ind-area" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${CHART_COLORS.accent}" stop-opacity="0.32"/><stop offset="100%" stop-color="${CHART_COLORS.accent}" stop-opacity="0"/></linearGradient></defs>
      ${grid}
      <path d="M${x(points[0][0]).toFixed(2)},${(height - B).toFixed(2)} ${points.map(p => `L${x(p[0]).toFixed(2)},${y(p[1]).toFixed(2)}`).join(' ')} L${x(points.at(-1)[0]).toFixed(2)},${(height - B).toFixed(2)} Z" fill="url(#ind-area)" stroke="none"/>
      ${reference === null ? '' : `<line x1="${L}" x2="${width - R}" y1="${y(reference)}" y2="${y(reference)}" stroke="var(--bearish)" stroke-dasharray="3 4"/><text x="${L + 5}" y="${y(reference) - 4}" fill="var(--bearish)" font-size="12" font-family="var(--font-mono)">Ref: ${reference}</text>`}
      <path d="${path}" stroke="${CHART_COLORS.accent}" stroke-width="2.2" fill="none" stroke-linejoin="round" stroke-linecap="round"/>
      <circle cx="${x(points.at(-1)[0])}" cy="${y(points.at(-1)[1])}" r="4" fill="var(--accent-cyan)"/>
      ${ticks}
      <g id="hover" visibility="hidden">
        <line id="hover-line" y1="${T}" y2="${height - B}" stroke="var(--text-secondary)" stroke-dasharray="3 3"/>
        <circle id="hover-dot" r="4.5" fill="${CHART_COLORS.accent}" stroke="${CHART_COLORS.outline}" stroke-width="2"/>
        <g id="hover-tip"><rect id="hover-tip-bg" rx="6" height="24" class="kchart-tip"/><text id="hover-tip-text" class="kchart-tip-text" y="0"></text></g>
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
    const tip = `${dateLabel(p[0])} · ${fmt(s, p[1])}`, tw = tip.length * 7 + 16;
    const tx = Math.min(Math.max(x(p[0]) - tw / 2, L), width - R - tw), ty = Math.max(y(p[1]) - 36, T);
    $('hover-tip-bg').setAttribute('x', tx); $('hover-tip-bg').setAttribute('y', ty); $('hover-tip-bg').setAttribute('width', tw);
    $('hover-tip-text').setAttribute('x', tx + 8); $('hover-tip-text').setAttribute('y', ty + 16); $('hover-tip-text').textContent = tip;
  };

  const inspectPoint = e => {
    const bx = root.getBoundingClientRect(), px = e.clientX - bx.left;
    let closest = 0;
    points.forEach((p, i) => {
      if (Math.abs(x(p[0]) - px) < Math.abs(x(points[closest][0]) - px)) closest = i;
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
    <p style="margin-top: var(--sp-2);"><a href="${s.url}" target="_blank" rel="noopener noreferrer">Official Source Reference <i data-lucide="external-link" style="width: 11px; height: 11px; vertical-align: middle;"></i></a></p>
  `;

  renderChart(s, r);
}

function initIndicatorControls() {
    // Observatory Filters & Search
    $('filters').innerHTML = ['All indicators', ...groups].map(g => `<button class="filter-btn ${g === state.group ? 'active' : ''}" data-group="${g}">${g}</button>`).join('');
    $('filters').addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b) return;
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
      if (state.obsSortCol === col) state.obsSortAsc = !state.obsSortAsc;
      else { state.obsSortCol = col; state.obsSortAsc = true; }
      renderRows();
    };
    $('th-name').addEventListener('click', () => setSort('name'));
    $('th-val').addEventListener('click', () => setSort('val'));
    $('th-rank').addEventListener('click', () => setSort('rank'));
  
    // Range buttons in Detail Sidebar
    $('ranges').addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b) return;
      state.years = b.dataset.years;
      document.querySelectorAll('#ranges button').forEach(btn => btn.classList.toggle('active', btn.dataset.years === state.years));
      renderDetail();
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
}

export { initIndicatorControls, renderDetail, renderRows };
