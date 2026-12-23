import { $ } from '../core/dom';
import { escape } from '../core/format';
import { showToast } from '../core/notifications';

export interface ResearchLogEntry {
  eventId?: string;
  type?: 'line' | 'block' | 'chunk' | string;
  ts?: number;
  stage?: string;
  level?: 'info' | 'ok' | 'warn' | 'error' | string;
  tag?: string;
  msg?: string;
  detail?: string;
  title?: string;
  body?: string;
  lang?: string;
  collapsed?: boolean;
  streamId?: string;
  kind?: 'response' | 'thought' | string;
  text?: string;
}

interface StoredItem {
  id: string;
  type: 'line' | 'block' | 'stream';
  elapsedMs: number;
  stage: string;
  level: string;
  tag: string;
  msg: string;
  detail: string;
  title: string;
  body: string;
  lang: string;
  collapsed: boolean;
  streamId?: string;
  kind?: string;
}

export type TerminalPreset = 'calendar' | 'news' | 'news-article' | 'brief';

export interface StartTerminalMeta {
  title: string;
  isPast?: boolean;
  preset?: TerminalPreset;
  force?: boolean;
  modeLabel?: string;
  viewLabel?: string;
  hideViewBtn?: boolean;
  onView?: () => void;
  onRetry?: (opts?: { force?: boolean }) => void;
}

interface PresetConfig {
  stages: Record<string, string>;
  badges: Record<string, string>;
  cursorHints: Record<string, string>;
  modeLabel: string;
  modeAttr: string;
  viewLabel: string;
  runningSummary: string;
}

interface ResearchSession {
  eventId: string;
  preset: TerminalPreset;
  title: string;
  isPast: boolean;
  force: boolean;
  modeLabel: string;
  viewLabel: string;
  hideViewBtn: boolean;
  onView?: () => void;
  onRetry?: (opts?: { force?: boolean }) => void;
  startedAt: number;
  endedAt: number | null;
  status: 'running' | 'done' | 'error';
  activeStage: string;
  completedStages: Set<string>;
  items: StoredItem[];
  streamMap: Map<string, StoredItem>;
  summaryText: string;
  receivedLiveEvents: boolean;
  cacheHit: boolean;
  hintTimer: any;
}

const STAGE_ORDER = ['indicators', 'crawl', 'nowcast', 'prompt', 'verify'] as const;
const STAGE_LABELS: Record<string, string> = {
  init: 'INIT',
  indicators: 'FRED',
  crawl: 'CRAWL',
  nowcast: 'QUANT',
  prompt: 'AI',
  verify: 'VERIFY',
  save: 'SAVE',
  engine: 'ENGINE',
  error: 'ERROR',
};
const STAGE_CURSOR_HINTS: Record<string, string> = {
  init: 'Booting Intelligent Engine worker…',
  indicators: 'Pulling FRED leading indicator series…',
  crawl: 'Crawling live official agencies, Fed docs & trusted news…',
  nowcast: 'Computing quantitative nowcast baseline & bounds…',
  prompt: 'Streaming live response from Intelligent Engine…',
  verify: 'Checking factual claims, citations & Gold transmission…',
  save: 'Saving verified analysis & freezing accuracy ledger…',
};

const PRESETS: Record<TerminalPreset, PresetConfig> = {
  calendar: {
    stages: {
      indicators: '1. Indicators',
      crawl: '2. Crawl',
      nowcast: '3. Nowcast',
      prompt: '4. AI Engine',
      verify: '5. Verify',
    },
    badges: STAGE_LABELS,
    cursorHints: STAGE_CURSOR_HINTS,
    modeLabel: 'BLIND FORECAST',
    modeAttr: 'blind',
    viewLabel: 'View Full Report',
    runningSummary: 'Running blind AI forecast & live crawl…',
  },
  news: {
    stages: {
      indicators: '1. Feeds',
      crawl: '2. Select',
      nowcast: '3. Backdrop',
      prompt: '4. AI Engine',
      verify: '5. Apply',
    },
    badges: {
      ...STAGE_LABELS,
      indicators: 'FEEDS',
      crawl: 'SELECT',
      nowcast: 'MACRO',
      verify: 'APPLY',
    },
    cursorHints: {
      init: 'Booting News AI Engine worker…',
      indicators: 'Checking live macro & FX RSS feeds…',
      crawl: 'Selecting top high-impact headlines for AI scoring…',
      nowcast: 'Loading live Gold, real yields & USD macro backdrop…',
      prompt: 'Streaming live Gold & USD impact tags from Intelligent Engine…',
      verify: 'Parsing & applying AI impact rationales to headlines…',
      save: 'Saving AI impact notes to local cache…',
    },
    modeLabel: 'NEWS AI',
    modeAttr: 'news',
    viewLabel: 'View Updated News',
    runningSummary: 'Scoring top macro headlines for Gold & USD impact…',
  },
  'news-article': {
    stages: {
      indicators: '1. Article',
      crawl: '2. Crawl',
      nowcast: '3. Backdrop',
      prompt: '4. AI Engine',
      verify: '5. Verdict',
    },
    badges: {
      ...STAGE_LABELS,
      indicators: 'NEWS',
      crawl: 'READ',
      nowcast: 'MACRO',
      verify: 'VERDICT',
    },
    cursorHints: {
      init: 'Booting News Desk AI worker…',
      indicators: 'Preparing target headline metadata…',
      crawl: 'Fetching full article text from publisher…',
      nowcast: 'Loading live Gold, real yields & USD macro backdrop…',
      prompt: 'Streaming deep Gold/USD news breakdown from Intelligent Engine…',
      verify: 'Building structured Gold/USD verdict & takeaways…',
      save: 'Updating headline AI tags in Markets & News…',
    },
    modeLabel: 'ARTICLE DEEP DIVE',
    modeAttr: 'news',
    viewLabel: 'Open Source Article',
    runningSummary: 'Reading article & streaming Gold/USD impact analysis…',
  },
  brief: {
    stages: {
      indicators: '1. Gather',
      crawl: '2. Facts',
      nowcast: '3. Context',
      prompt: '4. AI Engine',
      verify: '5. Verify',
    },
    badges: {
      ...STAGE_LABELS,
      indicators: 'GATHER',
      crawl: 'FACTS',
      nowcast: 'MACRO',
    },
    cursorHints: {
      init: 'Booting Morning Brief worker…',
      indicators: 'Gathering macro regime, calendar, surprises & headlines…',
      crawl: 'Assembling grounded daily fact sheet…',
      nowcast: 'Attaching live USD stance, Gold bias & top FX pairs…',
      prompt: 'Streaming AI morning brief from Intelligent Engine…',
      verify: 'Running claim verification against app data…',
      save: 'Saving daily morning brief…',
    },
    modeLabel: 'MORNING BRIEF',
    modeAttr: 'brief',
    viewLabel: 'View Morning Brief',
    runningSummary: 'Building live AI morning brief from today’s macro facts…',
  },
};

function presetOf(session?: ResearchSession | null): PresetConfig {
  return PRESETS[session?.preset || 'calendar'] || PRESETS.calendar;
}

const sessions = new Map<string, ResearchSession>();
let activeEventId: string | null = null;
let timerHandle: any = null;
let initialized = false;
let itemSeq = 0;
let callbacks: { onViewReport?: (eventId: string) => void; onRetry?: (eventId: string, opts?: { force?: boolean }) => void } = {};

function getDialog(): HTMLDialogElement | null {
  return $('research-terminal-dialog') as HTMLDialogElement | null;
}

function isResearchTerminalOpen(): boolean {
  const dialog = getDialog();
  return Boolean(dialog && (dialog.open || dialog.hasAttribute?.('open')));
}

function formatElapsed(ms: number): string {
  const clamped = Math.max(0, ms);
  const totalSec = clamped / 1000;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec - mins * 60;
  return `${String(mins).padStart(2, '0')}:${secs < 10 ? '0' : ''}${secs.toFixed(1)}`;
}

function renderStageBar(session: ResearchSession) {
  const root = $('research-term-stages');
  if (!root || typeof root.querySelectorAll !== 'function') return;
  const preset = presetOf(session);
  const pills = root.querySelectorAll('.rt-stage');
  const activeIdx = STAGE_ORDER.indexOf(session.activeStage as any);
  pills.forEach((pill: any) => {
    const st = String(pill.dataset?.stage || '');
    if (preset.stages[st]) pill.textContent = preset.stages[st];
    const idx = STAGE_ORDER.indexOf(st as any);
    let state = 'pending';
    if (session.preset === 'calendar' && session.isPast && (st === 'indicators' || st === 'nowcast')) {
      state = 'skipped';
    } else if (session.status === 'done' || session.completedStages.has(st) || (activeIdx >= 0 && idx >= 0 && idx < activeIdx)) {
      state = 'done';
    } else if (session.activeStage === st) {
      state = session.status === 'error' ? 'error' : 'active';
    } else if (session.activeStage === 'save' && idx >= 0) {
      state = 'done';
    }
    pill.setAttribute?.('data-state', state);
  });
}

function formatDetailHtml(rawDetail: string): string {
  const detail = rawDetail.trim();
  if (!detail) return '';
  if (/^https?:\/\//i.test(detail)) {
    return ` <a href="${escape(detail)}" target="_blank" rel="noopener noreferrer" class="rt-detail-link">${escape(detail)}</a>`;
  }
  return ` <span class="rt-detail">${escape(detail)}</span>`;
}

function formatItemHtml(item: StoredItem, badges: Record<string, string> = STAGE_LABELS): string {
  const stageKey = item.stage;
  const stageBadge = badges[stageKey] || STAGE_LABELS[stageKey] || stageKey.toUpperCase().slice(0, 7);
  const tagHtml = item.tag ? `<span class="rt-tag" data-level="${escape(item.level)}">${escape(item.tag)}</span>` : '';

  if (item.type === 'line') {
    return `<div class="rt-line" data-level="${escape(item.level)}" data-stage="${escape(stageKey)}"><span class="rt-ts">[${formatElapsed(item.elapsedMs)}]</span><span class="rt-stage-badge" data-stage="${escape(stageKey)}">${escape(stageBadge)}</span>${tagHtml}<span class="rt-msg">${escape(item.msg)}${formatDetailHtml(item.detail)}</span></div>`;
  }

  const isStream = item.type === 'stream';
  const kindClass = item.kind === 'thought' ? ' rt-block-thought' : isStream ? ' rt-block-stream' : '';
  const openAttr = item.collapsed ? '' : ' open';
  const countText = `${item.body.length.toLocaleString()} chars`;
  const detailLine = item.detail
    ? `<div class="rt-block-url">${formatDetailHtml(item.detail)}</div>`
    : '';
  const preClass = isStream ? 'rt-pre rt-pre-stream' : 'rt-pre';

  return `
    <details class="rt-block${kindClass}" data-item-id="${escape(item.id)}"${item.streamId ? ` data-stream-id="${escape(item.streamId)}"` : ''}${openAttr}>
      <summary class="rt-block-head">
        <span class="rt-ts">[${formatElapsed(item.elapsedMs)}]</span>
        <span class="rt-stage-badge" data-stage="${escape(stageKey)}">${escape(stageBadge)}</span>
        ${tagHtml}
        <span class="rt-block-title">${escape(item.title)}</span>
        <span class="rt-block-count" data-count-for="${escape(item.id)}">${escape(countText)}</span>
        <button type="button" class="rt-block-copy" data-copy-item="${escape(item.id)}" title="Copy this block">Copy</button>
      </summary>
      ${detailLine}
      <pre class="${preClass}" data-pre-for="${escape(item.id)}">${escape(item.body)}</pre>
    </details>
  `;
}

function scrollViewportToBottom(force = false) {
  const vp = $('research-term-viewport') as HTMLElement | null;
  if (!vp) return;
  const nearBottom = force || (vp.scrollHeight - vp.scrollTop - vp.clientHeight < 120);
  if (nearBottom) {
    try { vp.scrollTop = vp.scrollHeight; } catch {}
  }
}

function stopTimer() {
  if (timerHandle) {
    if (typeof clearInterval === 'function') clearInterval(timerHandle);
    timerHandle = null;
  }
}

function clearHintTimer(session?: ResearchSession | null) {
  if (session?.hintTimer) {
    if (typeof clearTimeout === 'function') clearTimeout(session.hintTimer);
    session.hintTimer = null;
  }
}

function syncTimerDisplay(session: ResearchSession) {
  const timerEl = $('research-term-timer');
  if (!timerEl) return;
  const end = session.endedAt ?? Date.now();
  timerEl.textContent = formatElapsed(end - session.startedAt);
}

function startTimer(session: ResearchSession) {
  stopTimer();
  syncTimerDisplay(session);
  if (session.status !== 'running') return;
  timerHandle = setInterval(() => {
    const cur = activeEventId ? sessions.get(activeEventId) : null;
    if (!cur || cur.status !== 'running' || !isResearchTerminalOpen()) {
      stopTimer();
      return;
    }
    syncTimerDisplay(cur);
  }, 100);
}

function formatCommandHtml(session: ResearchSession): string {
  if (session.preset === 'news') {
    const forceFlag = session.force ? ' <span class="rt-cmd-arg">--force</span>' : '';
    return `<span class="rt-cmd-prompt">$</span> <span class="rt-cmd-bin">macro-terminal</span> news <span class="rt-cmd-arg">--ai</span>${forceFlag}`;
  }
  if (session.preset === 'news-article') {
    const clipped = session.title.length > 72 ? `${session.title.slice(0, 69)}…` : session.title;
    return `<span class="rt-cmd-prompt">$</span> <span class="rt-cmd-bin">macro-terminal</span> news <span class="rt-cmd-arg">--article</span> <span class="rt-cmd-arg">"${escape(clipped)}"</span>`;
  }
  if (session.preset === 'brief') {
    return `<span class="rt-cmd-prompt">$</span> <span class="rt-cmd-bin">macro-terminal</span> brief <span class="rt-cmd-arg">--refresh</span>`;
  }
  const modeFlag = session.isPast ? 'post-mortem' : 'blind-forecast';
  return `<span class="rt-cmd-prompt">$</span> <span class="rt-cmd-bin">macro-terminal</span> analyze --event <span class="rt-cmd-arg">"${escape(session.title)}"</span> --mode <span class="rt-cmd-arg">${modeFlag}</span>`;
}

function syncControls(session: ResearchSession) {
  const preset = presetOf(session);
  const dot = $('research-term-dot');
  if (dot) dot.setAttribute?.('data-state', session.status);
  const titleEl = $('research-term-title');
  if (titleEl) titleEl.textContent = session.title || 'AI Research Terminal';
  const modeEl = $('research-term-mode');
  if (modeEl) {
    const label = session.modeLabel || (session.preset === 'calendar' ? (session.isPast ? 'POST-MORTEM' : 'BLIND FORECAST') : preset.modeLabel);
    const modeAttr = session.preset === 'calendar' ? (session.isPast ? 'post' : 'blind') : preset.modeAttr;
    modeEl.textContent = label;
    modeEl.setAttribute?.('data-mode', modeAttr);
  }
  const cmdEl = $('research-term-cmd');
  if (cmdEl) {
    cmdEl.innerHTML = formatCommandHtml(session);
  }
  const cursorLine = $('research-term-cursor-line');
  const cursorText = $('research-term-cursor-text');
  if (cursorLine) cursorLine.hidden = session.status !== 'running';
  if (cursorText && session.status === 'running') {
    cursorText.textContent = preset.cursorHints[session.activeStage] || STAGE_CURSOR_HINTS[session.activeStage] || 'Working…';
  }
  const summaryEl = $('research-term-summary');
  if (summaryEl) {
    summaryEl.textContent = session.summaryText;
    summaryEl.setAttribute?.('data-state', session.status);
  }

  const bgBtn = $('research-term-bg') as HTMLButtonElement | null;
  const retryBtn = $('research-term-retry') as HTMLButtonElement | null;
  const viewBtn = $('research-term-view') as HTMLButtonElement | null;
  const closeBtn = $('research-term-done-close') as HTMLButtonElement | null;
  if (bgBtn) bgBtn.hidden = session.status !== 'running';
  if (retryBtn) {
    const showForce = session.status === 'done' && session.cacheHit;
    retryBtn.hidden = !(session.status === 'error' || showForce);
    retryBtn.textContent = showForce ? 'Force Fresh Run' : 'Retry';
  }
  if (viewBtn) {
    viewBtn.hidden = session.status !== 'done' || session.hideViewBtn;
    viewBtn.textContent = session.viewLabel || preset.viewLabel;
  }
  if (closeBtn) closeBtn.hidden = session.status === 'running';

  renderStageBar(session);
  syncTimerDisplay(session);
}

function renderAllItems(session: ResearchSession) {
  const linesEl = $('research-term-lines');
  if (!linesEl) return;
  const badges = presetOf(session).badges;
  linesEl.innerHTML = session.items.map(it => formatItemHtml(it, badges)).join('');
  scrollViewportToBottom(true);
}

function showDialogForSession(session: ResearchSession) {
  const dialog = getDialog();
  if (!dialog) return;
  activeEventId = session.eventId;
  syncControls(session);
  renderAllItems(session);

  if (!isResearchTerminalOpen()) {
    if (typeof dialog.showModal === 'function') {
      dialog.showModal();
    } else {
      dialog.setAttribute?.('open', '');
      (dialog as any).open = true;
    }
  }
  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: dialog }); } catch {}
  }
  startTimer(session);
}

function advanceStage(session: ResearchSession, rawStage?: string, rawTag?: string) {
  const st = String(rawStage || '').toLowerCase();
  if (st && st !== 'engine' && st !== 'error') {
    const prevIdx = STAGE_ORDER.indexOf(session.activeStage as any);
    const nextIdx = STAGE_ORDER.indexOf(st as any);
    if (st === 'save') {
      for (const s of STAGE_ORDER) {
        if (!(session.isPast && (s === 'indicators' || s === 'nowcast'))) session.completedStages.add(s);
      }
      session.activeStage = 'save';
    } else if (nextIdx >= 0) {
      if (prevIdx >= 0 && nextIdx > prevIdx) {
        for (let i = prevIdx; i < nextIdx; i++) session.completedStages.add(STAGE_ORDER[i]);
      }
      session.activeStage = st;
    } else if (st === 'init') {
      session.activeStage = 'init';
    }
  }
  if (st === 'save' && String(rawTag || '').toUpperCase() === 'CACHE') {
    session.cacheHit = true;
  }
}

function pushItem(session: ResearchSession, entry: ResearchLogEntry) {
  const kindType = entry.type === 'block' ? 'block' : entry.type === 'chunk' ? 'chunk' : 'line';
  advanceStage(session, entry.stage, entry.tag);

  if (kindType === 'chunk') {
    const text = String(entry.text || '');
    if (!text) return;
    const streamId = String(entry.streamId || 'ai-out');
    let existing = session.streamMap.get(streamId);
    if (!existing) {
      existing = {
        id: `rt-${++itemSeq}`,
        type: 'stream',
        elapsedMs: Date.now() - session.startedAt,
        stage: String(entry.stage || 'prompt').toLowerCase(),
        level: 'ok',
        tag: String(entry.tag || (entry.kind === 'thought' ? 'THINK' : 'AI')),
        msg: '',
        detail: '',
        title: String(entry.title || (entry.kind === 'thought' ? 'AI Thinking' : 'AI Response')),
        body: text,
        lang: 'text',
        collapsed: false,
        streamId,
        kind: String(entry.kind || 'response'),
      };
      session.streamMap.set(streamId, existing);
      session.items.push(existing);
      if (activeEventId === session.eventId) {
        const linesEl = $('research-term-lines');
        if (linesEl) {
          linesEl.insertAdjacentHTML('beforeend', formatItemHtml(existing, presetOf(session).badges));
          scrollViewportToBottom(false);
        }
        syncControls(session);
      }
      return;
    }

    existing.body += text;
    if (activeEventId === session.eventId) {
      const linesEl = $('research-term-lines');
      const pre = linesEl?.querySelector?.(`[data-pre-for="${existing.id}"]`) as HTMLElement | null;
      const countEl = linesEl?.querySelector?.(`[data-count-for="${existing.id}"]`) as HTMLElement | null;
      if (pre) {
        pre.textContent = (pre.textContent || '') + text;
        if (countEl) countEl.textContent = `${existing.body.length.toLocaleString()} chars`;
      } else if (linesEl) {
        const badges = presetOf(session).badges;
        linesEl.innerHTML = session.items.map(it => formatItemHtml(it, badges)).join('');
      }
      scrollViewportToBottom(false);
    }
    return;
  }

  const item: StoredItem = {
    id: `rt-${++itemSeq}`,
    type: kindType === 'block' ? 'block' : 'line',
    elapsedMs: Date.now() - session.startedAt,
    stage: String(entry.stage || 'engine').toLowerCase(),
    level: ['ok', 'warn', 'error'].includes(String(entry.level || '')) ? String(entry.level) : 'info',
    tag: String(entry.tag || ''),
    msg: String(entry.msg || ''),
    detail: String(entry.detail || ''),
    title: String(entry.title || ''),
    body: String(entry.body || ''),
    lang: String(entry.lang || 'text'),
    collapsed: Boolean(entry.collapsed),
  };
  session.items.push(item);
  if (session.items.length > 1000) session.items.shift();

  if (activeEventId === session.eventId) {
    const linesEl = $('research-term-lines');
    if (linesEl) {
      linesEl.insertAdjacentHTML('beforeend', formatItemHtml(item, presetOf(session).badges));
      scrollViewportToBottom(false);
    }
    syncControls(session);
  }
}

function startResearchTerminal(eventId: string, meta: StartTerminalMeta) {
  clearHintTimer(sessions.get(eventId));
  const presetKey: TerminalPreset = meta.preset || 'calendar';
  const preset = PRESETS[presetKey] || PRESETS.calendar;
  const isPast = Boolean(meta.isPast);

  const session: ResearchSession = {
    eventId,
    preset: presetKey,
    title: meta.title || 'USD Economic Event',
    isPast,
    force: Boolean(meta.force),
    modeLabel: meta.modeLabel || '',
    viewLabel: meta.viewLabel || preset.viewLabel,
    hideViewBtn: Boolean(meta.hideViewBtn),
    onView: meta.onView,
    onRetry: meta.onRetry,
    startedAt: Date.now(),
    endedAt: null,
    status: 'running',
    activeStage: 'init',
    completedStages: new Set<string>(),
    items: [],
    streamMap: new Map<string, StoredItem>(),
    summaryText: presetKey === 'calendar'
      ? (isPast ? 'Running post-release forensic analysis…' : preset.runningSummary)
      : preset.runningSummary,
    receivedLiveEvents: false,
    cacheHit: false,
    hintTimer: null,
  };
  sessions.set(eventId, session);
  pushItem(session, {
    type: 'line',
    stage: 'init',
    tag: 'START',
    msg: `Spawning Python Intelligent Engine worker for ${session.title}`,
  });

  if (window.electronAPI?.isElectron) {
    session.hintTimer = setTimeout(() => {
      if (session.status === 'running' && !session.receivedLiveEvents) {
        pushItem(session, {
          type: 'line',
          stage: 'engine',
          level: 'info',
          tag: 'SYNC',
          msg: 'Worker running — waiting for live stream (quit & reopen Macro Terminal once if detailed crawl lines do not appear).',
        });
      }
    }, 3500);
  }

  showDialogForSession(session);
}

function appendResearchLog(entry: ResearchLogEntry) {
  if (!entry) return;
  if (!entry.msg && !entry.body && !entry.text) return;
  const targetId = entry.eventId || activeEventId;
  if (!targetId) return;
  const session = sessions.get(targetId);
  if (!session) return;
  session.receivedLiveEvents = true;
  clearHintTimer(session);
  pushItem(session, entry);
}

function completeResearchTerminal(eventId: string, researchData: any, summaryOverride?: string) {
  const session = sessions.get(eventId);
  if (!session) return;
  clearHintTimer(session);
  session.status = 'done';
  session.endedAt = Date.now();
  const elapsed = formatElapsed(session.endedAt - session.startedAt);
  let detail = String(summaryOverride || '').trim();
  if (!detail && session.preset === 'calendar') {
    const r = (researchData && researchData.research) ? researchData.research : (researchData || {});
    const parts: string[] = [];
    if (session.isPast) {
      if (r.actualValue) parts.push(`Actual: ${r.actualValue}`);
      if (r.predictionOutcome) parts.push(String(r.predictionOutcome));
    } else {
      if (r.predictedValue) parts.push(`Forecast: ${r.predictedValue}`);
      if (r.goldDirection) parts.push(`Gold: ${r.goldDirection}`);
    }
    const crawledN = Array.isArray(r.sources) && r.sources.length ? r.sources.length : Number(r.crawledCount || 0);
    if (crawledN > 0) parts.push(`${crawledN} source${crawledN === 1 ? '' : 's'}`);
    if (r.model) parts.push(String(r.model));
    detail = parts.join(' · ');
  }
  session.summaryText = detail ? `Completed in ${elapsed} · ${detail}` : `Completed in ${elapsed}`;

  pushItem(session, {
    type: 'line',
    stage: 'save',
    level: 'ok',
    tag: 'DONE',
    msg: `Analysis complete in ${elapsed}`,
    detail,
  });
  if (activeEventId === eventId) {
    syncControls(session);
    stopTimer();
    const viewBtn = $('research-term-view') as HTMLButtonElement | null;
    if (viewBtn && !viewBtn.hidden && isResearchTerminalOpen() && typeof viewBtn.focus === 'function') {
      try { viewBtn.focus(); } catch {}
    }
  }
}

function failResearchTerminal(eventId: string, errorMessage: string) {
  const session = sessions.get(eventId);
  if (!session) return;
  clearHintTimer(session);
  session.status = 'error';
  session.endedAt = Date.now();
  session.summaryText = `Failed: ${errorMessage}`;
  pushItem(session, {
    type: 'line',
    stage: 'error',
    level: 'error',
    tag: 'ERR',
    msg: errorMessage || 'Analysis failed.',
  });
  if (activeEventId === eventId) {
    syncControls(session);
    stopTimer();
  }
}

function hasResearchSession(eventId: string): boolean {
  return sessions.has(eventId);
}

function openResearchTerminal(eventId: string) {
  const session = sessions.get(eventId);
  if (session) showDialogForSession(session);
}

function closeResearchTerminal() {
  const dialog = getDialog();
  if (!dialog || !isResearchTerminalOpen()) return;
  if (typeof dialog.close === 'function') {
    dialog.close();
  } else {
    dialog.removeAttribute?.('open');
    (dialog as any).open = false;
    stopTimer();
  }
}

function installLightDismissFallback(dialog: HTMLDialogElement) {
  if (typeof HTMLDialogElement === 'undefined' || 'closedBy' in HTMLDialogElement.prototype) return;
  const isOutside = (e: PointerEvent) => {
    const rect = dialog.getBoundingClientRect();
    return e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom;
  };
  let pressedOutside = false;
  dialog.addEventListener('pointerdown', (e: PointerEvent) => { pressedOutside = isOutside(e); });
  dialog.addEventListener('pointerup', (e: PointerEvent) => {
    if (pressedOutside && isOutside(e)) dialog.close();
    pressedOutside = false;
  });
}

function initResearchTerminal(opts: typeof callbacks = {}) {
  callbacks = opts;
  if (initialized) return;
  initialized = true;

  const dialog = getDialog();
  if (dialog) {
    installLightDismissFallback(dialog);
    dialog.addEventListener('close', () => {
      try { dialog.returnValue = ''; } catch {}
      stopTimer();
    });
  }

  $('research-term-lines')?.addEventListener('click', async (event: MouseEvent) => {
    const btn = (event.target as Element | null)?.closest?.('[data-copy-item]') as HTMLElement | null;
    if (!btn) return;
    event.preventDefault();
    event.stopPropagation();
    const itemId = btn.dataset?.copyItem || '';
    const session = activeEventId ? sessions.get(activeEventId) : null;
    const item = session?.items.find(it => it.id === itemId);
    if (!item) return;
    try {
      await navigator.clipboard?.writeText(item.body);
      showToast(`Copied ${item.title || 'block'}`, 'success', 'AI Research Terminal');
    } catch {
      showToast('Copy unavailable in this environment', 'info', 'AI Research Terminal');
    }
  });

  $('research-term-close')?.addEventListener('click', () => closeResearchTerminal());
  $('research-term-bg')?.addEventListener('click', () => closeResearchTerminal());
  $('research-term-done-close')?.addEventListener('click', () => closeResearchTerminal());
  $('research-term-view')?.addEventListener('click', () => {
    const eid = activeEventId;
    const session = eid ? sessions.get(eid) : null;
    closeResearchTerminal();
    if (session?.onView) {
      session.onView();
    } else if (eid && session?.preset === 'calendar') {
      callbacks.onViewReport?.(eid);
    }
  });
  $('research-term-retry')?.addEventListener('click', () => {
    const eid = activeEventId;
    const session = eid ? sessions.get(eid) : null;
    const opts = { force: Boolean(session?.cacheHit) };
    if (session?.onRetry) {
      session.onRetry(opts);
    } else if (eid) {
      callbacks.onRetry?.(eid, opts);
    }
  });
  $('research-term-copy')?.addEventListener('click', async () => {
    const session = activeEventId ? sessions.get(activeEventId) : null;
    if (!session) return;
    const badges = presetOf(session).badges;
    const text = session.items.map(it => {
      const stage = badges[it.stage] || STAGE_LABELS[it.stage] || 'ENGINE';
      if (it.type === 'line') {
        return `[${formatElapsed(it.elapsedMs)}] [${stage}]${it.tag ? ` [${it.tag}]` : ''} ${it.msg}${it.detail ? ` — ${it.detail}` : ''}`;
      }
      return `\n[${formatElapsed(it.elapsedMs)}] [${stage}] === ${it.title} ===${it.detail ? `\nURL: ${it.detail}` : ''}\n${it.body}\n`;
    }).join('\n');
    try {
      await navigator.clipboard?.writeText(text);
      showToast('Full research terminal transcript copied', 'success', 'AI Research Terminal');
    } catch {
      showToast('Copy unavailable in this environment', 'info', 'AI Research Terminal');
    }
  });

  window.electronAPI?.onResearchLog?.((entry: ResearchLogEntry) => {
    appendResearchLog(entry);
  });
}

export {
  appendResearchLog,
  closeResearchTerminal,
  completeResearchTerminal,
  failResearchTerminal,
  hasResearchSession,
  initResearchTerminal,
  isResearchTerminalOpen,
  openResearchTerminal,
  startResearchTerminal,
};
