# Dense B1 UI, phase 1 (tokens, components, layer fold, shell) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every view of the Electron terminal the dense B1 look (flat surfaces, hairlines, 28px table rows, monospaced figures, Kairos blue) by rewriting the design tokens, replacing four stacked override layers with one set of shared components, and trimming shell chrome, with no TypeScript change.

**Architecture:** The stylesheet is 15 ordered partials in `electron/ui/styles/`, joined by name by `scripts/build_renderer.ts`. Four new partials (`00-tokens`, `10-base`, `20-shell`, `30-components`) are written in full; an apply script (`fold.py`) deletes the old shared partials and override layers, moves their view-specific rules into the view partials by exact line range, and deletes view rules that would re-style a shared component. A second apply script edits `template.html` for the shell. A check script (`check_phase1.py`) is written first, fails on the current tree, and passes after each task.

**Tech Stack:** Plain CSS partials, HTML template, TypeScript renderer (unchanged), Electron 44 for offscreen screenshots, Python 3 apply and check scripts, Biome and ruff lint, CI on GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-11-04-dense-b1-ui-design.md`

---

## Read this first

**Verified.** Every script below was replayed, in order, on a clean worktree of branch `ui/dense-b1` at commit `fdc155e`. `check_phase1.py` failed first (33 failures for `css`, 8 for `shell`) and passed after each task. After each task `npm run test:renderer` passed (all 9 suites), `npm run lint` and `npm run lint:py` exited 0 (Biome warnings went from 397 on `main` to 388; no errors), and `scripts/build_dashboard.py` rebuilt `electron/ui/index.html` with 17 indicators. Screenshots of all 11 views in both themes were taken before and after against the live dashboard.

**Scope.** This plan is phase 1 of the spec (sections 1, 2, 3, 5 and 6). Phase 2 (the 11 per-view markup changes of spec section 4) gets its own plan, written after this one lands, because each view's markup is rewritten against the classes and screenshots this phase produces.

**Conventions**

- Run every command from the repository root, on branch `ui/dense-b1`.
- Python: use `/usr/local/bin/python3` (it has `openpyxl`; the pyenv `python3` does not, and `npm run build` would fail under it). Commands below spell it `$PY`: run `PY=/usr/local/bin/python3` once per shell.
- Electron from a VS Code terminal: VS Code sets `ELECTRON_RUN_AS_NODE`; prefix Electron with `env -u ELECTRON_RUN_AS_NODE`.
- Helper scripts live in `.local/ui-b1/` (git-ignored, like the rest of `.local/`). They are not committed.
- Stage only the files each commit step lists. Never `git add -A` or `git add .`: `electron/runtime.ts` and `scripts/package_windows.sh` carry unrelated uncommitted changes (the private Windows build) and must stay out of these commits.
- `python -m pytest -q scripts` has 6 failures in `scripts/test_analysis_export.py` on this machine before and after this work: `/usr/local/bin/python3` lacks `reportlab`. They are unrelated (CI installs `requirements.txt`). Expect `6 failed, 224 passed` locally; CI must be fully green.
- `electron/ui/index.html` and `electron/ui/style.css` are generated and git-ignored. Rebuild them, never edit them.

**Deviations from the approved spec** (found while building; the spec stays the record of intent)

1. **Two phase-1 commits, not three.** Tokens cannot land alone: the old `95-v18-identity` layer reads the glass and glow tokens the new token file removes, so panels would turn transparent between commits. Tokens, fonts and the layer fold are one commit (Task 1); the shell is the second (Task 2).
2. **15 partials become 12, not 11.** `70-readability-v2` and `80-components` also carried Markets, Trading, Accuracy-analytics and Risk & models rules, which had no view partial. They move to two new partials, `44-markets-trading.css` and `45-review.css`. `61-badges-scorecard` is folded too (its tags into `30-components`, its scorecard rules into `40-overview`, its calendar note rules into `43`).
3. **`@font-face` stays in `00-tokens.css`**, next to the existing Inter declaration, rather than moving to `10-base`.
4. **`--text-faint` is decoration only.** `#5E6B85` on the dark background is 3.6:1, below AA for 10px text, so column headers and stat labels use `--text-muted`; `--text-faint` is kept for hover borders and hints.
5. **Two `!important` stay:** the reduced-motion override and `.tab-hidden` (it must beat every panel's own `display`). The other ten go.
6. **The Calendar Refresh stays in the calendar toolbar** until phase 2 moves that toolbar (spec section 4, view 3). The other six page Refresh buttons become header icon buttons here.
7. **OK freshness tags ("Recently retrieved") still show** after phase 1. Hiding them globally would blank the status column of Overview > Data sources, so it is done per view in phase 2 (Indicators).

## File structure

| File | Change | Responsibility |
|---|---|---|
| `electron/ui/styles/00-tokens.css` | rewrite (Task 1) | B1 tokens, both themes; `@font-face` for Inter and JetBrains Mono |
| `electron/ui/styles/10-base.css` | create (Task 1) | Reset, document, form elements, links, focus ring, figures, motion |
| `electron/ui/styles/20-shell.css` | create (Task 1) | Sidebar, top bar, page header, operation line, command bar |
| `electron/ui/styles/30-components.css` | create (Task 1) | Panel, tabs, toolbar, buttons, fields, tag, stat strip, data table, notice, figures, states, popovers |
| `electron/ui/styles/40-overview.css` … `43-calendar-analysis.css`, `50-toasts-alerts.css`, `60-workspace-controls.css` | modify (Task 1, by `fold.py`) | View layout only; receive their rules from the deleted layers |
| `electron/ui/styles/44-markets-trading.css`, `45-review.css` | create (Task 1, by `fold.py`) | Markets/Trading and Accuracy/Risk rules from the deleted layers |
| `electron/ui/styles/10-base-brand.css`, `20-shell-layout.css`, `30-panels.css`, `61-badges-scorecard.css`, `70-readability-v2.css`, `80-components.css`, `90-v17-design.css`, `95-v18-identity.css` | delete (Task 1) | Replaced by 10/20/30 and the moves above |
| `electron/ui/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2`, `JetBrainsMono-LICENSE.txt` | create (Task 1) | Bundled figure font (OFL), so Windows renders like macOS |
| `electron/ui/template.html` | modify (Task 2) | "Refresh data" label, six page Refresh icon buttons, footer removed |
| `.local/ui-b1/check_phase1.py` | create (Task 0), not committed | The phase-1 checks |
| `.local/ui-b1/capture.js` | create (Task 0), not committed | Offscreen screenshots of all views in both themes |
| `.local/ui-b1/new/*.css`, `fold.py`, `shell_template.py` | create (Tasks 1, 2), not committed | Sources and apply scripts |

---

### Task 0: Checks and baseline screenshots

**Files:**
- Create: `.local/ui-b1/check_phase1.py`
- Create: `.local/ui-b1/capture.js`

- [ ] **Step 1: Write the check script**

Create `.local/ui-b1/check_phase1.py`:

```python
"""Phase 1 checks for the dense B1 redesign. Exit 1 with a list of failures, 0 when all pass.
usage: python3 check_phase1.py <repo root> [css|shell|all]
"""
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1])
scope = sys.argv[2] if len(sys.argv) > 2 else 'all'
styles = root / 'electron' / 'ui' / 'styles'
fails = []


def check(ok, message):
    if not ok:
        fails.append(message)


def css(name):
    path = styles / name
    return path.read_text() if path.exists() else ''


if scope in ('css', 'all'):
    expected = ['00-tokens.css', '10-base.css', '20-shell.css', '30-components.css', '40-overview.css',
                '41-fx-matrix.css', '42-indicators.css', '43-calendar-analysis.css', '44-markets-trading.css',
                '45-review.css', '50-toasts-alerts.css', '60-workspace-controls.css']
    names = sorted(p.name for p in styles.glob('*.css'))
    check(names == expected, f'partials are {names}')
    everything = ''.join(css(n) for n in names)
    for name in names:
        text = css(name)
        check(text.count('{') == text.count('}'), f'{name}: unbalanced braces')
    important = re.findall(r'[^\n]*!important[^\n]*', everything)
    check(len(important) == 2 and all('tab-hidden' in line or 'animation: none' in line for line in important),
          f'unexpected !important rules: {important}')
    for token in ('--app-glow', '--glass-', '--glow-accent', '--hero-long', '--hero-cash', '--hero-na', '--shadow-glow',
                  'blur(', 'text-shadow'):
        check(token not in everything, f'decoration still present: {token}')
    tokens = css('00-tokens.css')
    for decl in ('--bg: #04060C;', '--bg-card: #0A0E1A;', '--border: #161D2E;', '--fs-body: 12px;', '--fs-h1: 18px;',
                 '--fs-hero: 28px;', '--row-h: 28px;', '--radius-card: 6px;', '--sidebar-w: 184px;', '--topbar-h: 36px;',
                 '--bg: #F5F7FA;', '--text-main: #141C2B;', '--font-num: var(--font-mono);'):
        check(decl in tokens, f'00-tokens.css lacks {decl}')
    check('"JetBrains Mono Variable"' in tokens, 'JetBrains Mono @font-face missing')
    font = root / 'electron' / 'ui' / 'vendor' / 'fonts' / 'jetbrains-mono-latin-wght-normal.woff2'
    check(font.exists() and font.read_bytes()[:4] == b'wOF2', 'bundled JetBrains Mono woff2 missing or not WOFF2')
    check((font.parent / 'JetBrainsMono-LICENSE.txt').exists(), 'JetBrains Mono licence file missing')
    components = css('30-components.css')
    for selector in ('.view-tabs, [data-tablist], .tab-bar {', '.stat-strip {', '.notice, .fx-warn', '.btn-primary, .btn-secondary, .btn-ghost, .btn-icon, .btn {',
                     '.badge, .badge-pill, .kpi-pill'):
        check(selector in components, f'30-components.css lacks {selector}')
    check('.nav-item kbd { display: none; }' in css('20-shell.css'), 'sidebar shortcut numbers still shown')

if scope in ('shell', 'all'):
    html = (root / 'electron' / 'ui' / 'template.html').read_text()
    check('<span>Refresh data</span>' in html, 'top-bar Refresh is not labelled "Refresh data"')
    check('<footer' not in html, 'page footer still present')
    for ident in ('mk-refresh', 'tr-refresh', 'fx-refresh', 'pro-refresh', 'refresh-analytics', 'refresh-workspace'):
        m = re.search(r'<button[^>]*id="' + ident + r'"[^>]*>', html)
        check(m is not None and 'class="btn-icon"' in m.group(0) and 'aria-label="' in m.group(0),
              f'#{ident} is not an icon button with an aria-label')
    check(html.count('id="refresh-calendar"') == 1, '#refresh-calendar missing (it moves in phase 2, not here)')

if fails:
    print(f'FAIL ({len(fails)}):')
    for message in fails:
        print('  -', message)
    sys.exit(1)
print(f'PASS: phase 1 {scope} checks')
```

- [ ] **Step 2: Run it to verify it fails on the current tree**

Run: `$PY .local/ui-b1/check_phase1.py . all`
Expected: exit 1, first lines:

```
FAIL (41):
  - partials are ['00-tokens.css', '10-base-brand.css', '20-shell-layout.css', ...]
  - unexpected !important rules: [...]
```

(`css` alone reports 33 failures, `shell` alone 8.)

- [ ] **Step 3: Write the screenshot script**

Create `.local/ui-b1/capture.js`. It loads the live dashboard on `127.0.0.1:8765`, swaps the page's inline stylesheet for the partials in a given folder (so CSS drafts compare like for like), and captures every view in dark then light:

```js
// Offscreen capture of every top-level view in both themes, against the live dashboard on :8765, with the page's
// inline stylesheet replaced by the partials in <stylesDir> (so CSS-only drafts can be compared like for like).
//   Electron cap2.js <outDir> <stylesDir> [views,comma,separated]
const fs = require('node:fs'); const os = require('node:os'); const path = require('node:path');
const { app, BrowserWindow } = require('electron');
const [outDir, stylesDir, only = ''] = process.argv.slice(2);
const wait = ms => new Promise(r => setTimeout(r, ms));
app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'kairos-cap2-')));
app.on('window-all-closed', () => {});

function stylesheet() {
  const files = fs.readdirSync(stylesDir).filter(f => f.endsWith('.css')).sort();
  let css = files.map(f => fs.readFileSync(path.join(stylesDir, f), 'utf8')).join('');
  // Fonts the live server may not have yet: inline them as data URIs.
  const fontsDir = path.join(stylesDir, '..', 'vendor', 'fonts');
  css = css.replace(/url\(["']?\.\/vendor\/fonts\/([^"')]+)["']?\)/g, (m, name) => {
    const file = path.join(fontsDir, name);
    return fs.existsSync(file) ? `url("data:font/woff2;base64,${fs.readFileSync(file).toString('base64')}")` : m;
  });
  return css;
}

app.whenReady().then(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const css = stylesheet();
  const win = new BrowserWindow({ width: 1440, height: 1000, show: false, useContentSize: true,
    webPreferences: { offscreen: true, backgroundThrottling: false } });
  await win.loadURL('http://127.0.0.1:8765/'); await wait(5000);
  const run = c => win.webContents.executeJavaScript(c);
  await run(`(() => { const s = [...document.querySelectorAll('style')].sort((a, b) => b.textContent.length - a.textContent.length)[0]; s.textContent = ${JSON.stringify(css)}; })()`);
  await wait(800);
  let views = await run("[...document.querySelectorAll('.nav-item[data-view]')].map(b => b.dataset.view)");
  if (only) views = views.filter(v => only.split(',').includes(v));
  const loaded = new Set();
  for (const theme of ['dark', 'light']) {
    await run(`quantraTerminal.setTheme('${theme}', false)`); await wait(600);
    for (const v of views) {
      try {
        await run(`quantraTerminal.switchView('${v}'); window.scrollTo(0, 0)`);
        await wait(loaded.has(v) ? 1500 : (v === 'markets' || v === 'fx' ? 12000 : 3500)); loaded.add(v);
        fs.writeFileSync(path.join(outDir, `${theme}-${v}.png`), (await win.webContents.capturePage()).toPNG());
      } catch (e) { console.log('fail', theme, v, e.message); }
    }
  }
  console.log('done', views.length * 2);
  app.exit(0);
});
```

- [ ] **Step 4: Start the dashboard server**

Run (background): `$PY scripts/serve_dashboard.py`
Then: `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/`
Expected: `200`. If port 8765 is taken by an old server, stop it first.

- [ ] **Step 5: Capture the baseline**

Run: `env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/ui-b1/capture.js .local/ui-b1/shots/before electron/ui/styles`
Expected: last line `done 22`; 22 PNGs named `dark-<view>.png` and `light-<view>.png`.

---

### Task 1: Tokens, fonts and the layer fold

**Files:**
- Rewrite: `electron/ui/styles/00-tokens.css`
- Create: `electron/ui/styles/10-base.css`, `20-shell.css`, `30-components.css`, `44-markets-trading.css`, `45-review.css`
- Modify: `electron/ui/styles/40-overview.css`, `41-fx-matrix.css`, `42-indicators.css`, `43-calendar-analysis.css`, `50-toasts-alerts.css`, `60-workspace-controls.css`
- Delete: `electron/ui/styles/10-base-brand.css`, `20-shell-layout.css`, `30-panels.css`, `61-badges-scorecard.css`, `70-readability-v2.css`, `80-components.css`, `90-v17-design.css`, `95-v18-identity.css`
- Create: `electron/ui/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2`, `electron/ui/vendor/fonts/JetBrainsMono-LICENSE.txt`
- Test: `.local/ui-b1/check_phase1.py . css`

- [ ] **Step 1: Confirm the CSS checks fail**

Run: `$PY .local/ui-b1/check_phase1.py . css`
Expected: `FAIL (33):` and exit 1.

- [ ] **Step 2: Add JetBrains Mono (same package family and file naming as the bundled Inter)**

```bash
curl -fsSL -o electron/ui/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2 \
  "https://cdn.jsdelivr.net/npm/@fontsource-variable/jetbrains-mono@5.2.8/files/jetbrains-mono-latin-wght-normal.woff2"
curl -fsSL -o electron/ui/vendor/fonts/JetBrainsMono-LICENSE.txt \
  "https://cdn.jsdelivr.net/npm/@fontsource-variable/jetbrains-mono@5.2.8/LICENSE"
shasum -a 256 -c <<'EOF'
18be452724bfdc236c074ca94a249a7f41a86752c7d04ab258ce9ed5651f6a7e  electron/ui/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2
403581b69dac5cff4079205e01c6b467e56af449ecbd7247693ddb1baafa005b  electron/ui/vendor/fonts/JetBrainsMono-LICENSE.txt
EOF
```

Expected: both lines end in `OK`.

- [ ] **Step 3: Write the token file source**

Create `.local/ui-b1/new/00-tokens.css` (it replaces `electron/ui/styles/00-tokens.css` in Step 8). Every token name that TypeScript, the template or a kept partial reads is still defined; the glass, glow and hero tokens are gone.

```css
@font-face { font-family: "Inter Variable"; src: url("./vendor/fonts/inter-latin-wght-normal.woff2") format("woff2-variations"); font-weight: 100 900; font-style: normal; font-display: swap; }
@font-face { font-family: "JetBrains Mono Variable"; src: url("./vendor/fonts/jetbrains-mono-latin-wght-normal.woff2") format("woff2-variations"); font-weight: 100 800; font-style: normal; font-display: swap; }

/* ==========================================================================
   KAIROS MACRO TERMINAL: DESIGN TOKENS (B1 "dense, still Kairos")
   Flat surfaces, hairline borders, dense tables, monospaced figures.
   Spec: docs/superpowers/specs/2026-11-04-dense-b1-ui-design.md
   ========================================================================== */
:root, [data-theme="dark"] {

  /* Type: Inter for words, JetBrains Mono for figures. Use these, never raw px. */
  --font-sans: "Inter Variable", "Inter", -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", sans-serif;
  --font-mono: "JetBrains Mono Variable", "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --font-num: var(--font-mono); --num-features: "tnum" 1, "lnum" 1, "zero" 1;
  --fs-micro: 10px;                                        /* column headers, stat-strip labels */
  --fs-label: 11px;  --fw-label: 600; --ls-label: .02em;   /* field labels, tags */
  --fs-meta: 11px;   --fw-meta: 500;                       /* timestamps, sources, footnotes */
  --fs-body: 12px;   --fw-body: 400;                       /* UI text, table cells */
  --fs-prose: 13px;                                        /* briefs, research, model cards */
  --fs-value: 13px;  --fw-value: 600;                      /* inline values, panel titles */
  --fs-title: 15px;  --fw-title: 650;                      /* sub-page titles, detail headings */
  --fs-page: 18px;   --fw-page: 650;                       /* page title */
  --fs-h1: 18px;
  --fs-display: 22px;                                      /* single headline numbers */
  --fs-kpi: 16px;
  --fs-hero: 28px;                                         /* gold call */
  --lh-tight: 1.2; --lh-snug: 1.35; --lh-body: 1.5; --lh-prose: 1.55;

  /* Space and density */
  --sp-0: 2px; --sp-1: 4px; --sp-2: 8px; --sp-3: 12px; --sp-4: 16px; --sp-5: 24px; --sp-6: 32px;
  --card-pad: var(--sp-3); --card-gap: var(--sp-3); --section-gap: var(--sp-4);
  --cell-pad-y: var(--sp-1); --cell-pad-x: var(--sp-2); --row-h: 28px;
  --control-h: 26px; --topbar-h: 36px; --panel-head-h: 32px;
  --sidebar-w: 184px; --sidebar-w-collapsed: 56px;

  /* Shape: small radii, hairlines, no decorative shadows */
  --radius-xs: 3px; --radius-sm: 4px; --radius-md: 4px; --radius-lg: 6px; --radius-xl: 6px; --radius-full: 999px;
  --radius-card: 6px; --radius-control: 4px; --radius-tag: 3px; --radius-bar: 3px;

  /* Kairos brand palette, sampled from assets/kairos-logo.png (logo and brand mark only) */
  --kairos-navy: #010318;
  --kairos-blue: #0059FD;
  --kairos-sky: #37AAFD;
  --kairos-ice: #F2F9FF;
  --brand-gradient: linear-gradient(135deg, #2F6BFF 0%, #4D9BFF 55%, #7FD0FF 100%);

  color-scheme: dark;
  --bg: #04060C;
  --bg-gradient: none;
  --bg-surface: #070A13;       /* top bar, sidebar, table header band */
  --bg-card: #0A0E1A;          /* panels */
  --bg-card-hover: #0E1528;    /* row and item hover, active nav item */
  --bg-card-solid: #0A0E1A;
  --bg-inset: #070A13;         /* inputs, inset wells */
  --bg-overlay: rgba(2, 3, 8, 0.78);
  --bg-hover: var(--bg-card-hover);

  --border: #161D2E;           /* hairline */
  --border-subtle: #111726;    /* row separators */
  --border-hover: #232D45;     /* control borders */
  --border-focus: #4D9BFF;
  --border-card: #161D2E;
  --border-light: #232D45;

  --text-main: #DCE3F0;
  --text-secondary: #A9B5CA;
  --text-muted: #7D8BA6;
  --text-faint: #5E6B85;       /* decoration only (dividers, hints); never the only carrier of meaning */
  --text-highlight: #FFFFFF;

  --bullish: #2FD4A7;
  --bullish-bg: rgba(47, 212, 167, 0.12);
  --bullish-border: rgba(47, 212, 167, 0.32);
  --bearish: #FF7B72;
  --bearish-bg: rgba(255, 123, 114, 0.12);
  --bearish-border: rgba(255, 123, 114, 0.34);
  --neutral: #E8B84A;
  --neutral-bg: rgba(232, 184, 74, 0.12);
  --neutral-border: rgba(232, 184, 74, 0.32);

  --accent-blue: #2F6BFF;      /* fill: primary buttons */
  --accent-cyan: #4D9BFF;      /* text: links, active tab, focus */
  --accent-cyan-bg: rgba(77, 155, 255, 0.12);
  --accent-cyan-border: rgba(77, 155, 255, 0.36);
  --accent-purple: #A9B6CC;
  --accent-purple-border: rgba(162, 169, 181, 0.18);
  --accent: var(--accent-blue); --accent-text: var(--accent-cyan);
  --accent-tint-1: rgba(77, 155, 255, 0.06); --accent-tint-2: rgba(77, 155, 255, 0.12); --accent-tint-3: rgba(77, 155, 255, 0.24); --accent-strong: rgba(47, 107, 255, 0.45);
  --on-accent: #FFFFFF;

  --overlay-1: rgba(180, 193, 216, 0.03); --overlay-2: rgba(180, 193, 216, 0.06); --overlay-3: rgba(180, 193, 216, 0.10); --overlay-5: rgba(180, 193, 216, 0.30);
  --row-zebra: transparent; --row-hover: var(--bg-card-hover);
  --chart-grid: rgba(134, 150, 178, 0.10);
  --chart-crosshair: rgba(134, 150, 178, 0.35);

  --shadow-sm: none; --shadow-md: none; --shadow-card: none;
  --shadow-lg: 0 16px 32px -4px rgba(0, 0, 0, 0.5), 0 4px 12px -2px rgba(0, 0, 0, 0.3);
  --shadow-pop: 0 18px 48px -6px rgba(0, 0, 0, 0.55), 0 4px 12px rgba(0, 0, 0, 0.3);
  --scrim: rgba(0, 0, 0, 0.5);

  --transition-fast: 120ms ease; --dur-fast: 120ms; --dur-med: 200ms; --ease: cubic-bezier(0.2, 0.8, 0.2, 1);
}

[data-theme="light"] {
  color-scheme: light;
  --bg: #F5F7FA;
  --bg-gradient: none;
  --bg-surface: #FFFFFF;
  --bg-card: #FFFFFF;
  --bg-card-hover: #EEF3FC;
  --bg-card-solid: #FFFFFF;
  --bg-inset: #F0F3F7;
  --bg-overlay: rgba(15, 23, 42, 0.4);

  --border: #DDE3EC;
  --border-subtle: #E9EDF3;
  --border-hover: #C5CFDD;
  --border-focus: #0B4FE0;
  --border-card: #DDE3EC;
  --border-light: #C5CFDD;

  --text-main: #141C2B;
  --text-secondary: #3A4A62;
  --text-muted: #5A6880;
  --text-faint: #8592A8;
  --text-highlight: #0B1220;

  --bullish: #0B7F66;
  --bullish-bg: rgba(5, 150, 105, 0.1);
  --bullish-border: rgba(5, 150, 105, 0.25);
  --bearish: #C2402F;
  --bearish-bg: rgba(225, 29, 72, 0.1);
  --bearish-border: rgba(225, 29, 72, 0.25);
  --neutral: #8A5A00;
  --neutral-bg: rgba(217, 119, 6, 0.1);
  --neutral-border: rgba(217, 119, 6, 0.25);

  --accent-blue: #0B4FE0;
  --accent-cyan: #0B4FE0;
  --accent-cyan-bg: rgba(1, 61, 209, 0.08);
  --accent-cyan-border: rgba(1, 61, 209, 0.25);
  --accent-purple: #606b79;
  --accent-purple-border: rgba(96, 107, 121, 0.15);
  --accent-tint-1: rgba(11, 79, 224, 0.04); --accent-tint-2: rgba(11, 79, 224, 0.08); --accent-tint-3: rgba(11, 79, 224, 0.16); --accent-strong: rgba(11, 79, 224, 0.35);
  --on-accent: #ffffff;

  --overlay-1: rgba(30, 42, 61, 0.025); --overlay-2: rgba(30, 42, 61, 0.05); --overlay-3: rgba(30, 42, 61, 0.08); --overlay-5: rgba(30, 42, 61, 0.28);
  --chart-grid: rgba(15, 23, 42, 0.06);
  --chart-crosshair: rgba(15, 23, 42, 0.2);

  --shadow-lg: 0 12px 24px -2px rgba(15, 23, 42, 0.1);
  --shadow-pop: 0 16px 40px -6px rgba(15, 23, 42, 0.18);
  --scrim: rgba(15, 23, 42, 0.35);
}
```

- [ ] **Step 4: Write the base source**

Create `.local/ui-b1/new/10-base.css`:

```css
/* --------------------------------------------------------------------------
   BASE: reset, document, form elements, links, focus, figures, motion
   -------------------------------------------------------------------------- */
* { box-sizing: border-box; margin: 0; padding: 0; }

html, body {
  min-height: 100vh;
  background: var(--bg);
  color: var(--text-main);
  font-family: var(--font-sans);
  font-size: var(--fs-body);
  font-weight: var(--fw-body);
  line-height: var(--lh-body);
  font-feature-settings: "cv11" 1, "ss01" 1;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}
p, li, dd, td { line-height: var(--lh-body); }

::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: var(--overlay-5); border-radius: var(--radius-xs); }

button, input, select, textarea { font-family: inherit; font-size: inherit; color: inherit; outline: none; }
button { cursor: pointer; user-select: none; transition: background-color var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease); }
button:disabled { opacity: .45; cursor: not-allowed; }

a { color: var(--accent-cyan); text-decoration: none; }
a:hover { text-decoration: underline; }

:focus-visible { outline: 2px solid var(--border-focus); outline-offset: 2px; }

/* Figures: tabular lining numerals wherever numbers line up; mono where they are read as data */
.num, td, kbd, .value, [data-num], .update-val, .world-clock, .kpi-value, .home-tile-value, .fx-score { font-variant-numeric: tabular-nums lining-nums; font-feature-settings: var(--num-features); }
svg text { font-family: var(--font-sans); font-variant-numeric: tabular-nums; }

.bullish, .positive, .up { color: var(--bullish); }
.bearish, .down { color: var(--bearish); }
[data-dir="1"] { color: var(--bullish); }
[data-dir="-1"] { color: var(--bearish); }
.nowrap { white-space: nowrap; }

/* View transitions */
.view-section.active, .view-section:not([hidden]) { animation: kairos-fade-in var(--dur-med) var(--ease); }
@keyframes kairos-fade-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
@keyframes slideDown { from { opacity: 0; transform: translateY(-8px); } to { opacity: 1; transform: translateY(0); } }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
}
```

- [ ] **Step 5: Write the shell source**

Create `.local/ui-b1/new/20-shell.css`. Sidebar 184px, top bar 36px, active item marked by a 2px accent bar, view shortcuts hidden in the sidebar (they still work and are listed in the shortcuts dialog and command bar), page header with one muted line:

```css
/* --------------------------------------------------------------------------
   APP SHELL: sidebar, top bar, page header, command bar
   -------------------------------------------------------------------------- */
.app-shell { display: grid; grid-template-columns: var(--sidebar-w) minmax(0, 1fr); min-height: 100vh; transition: grid-template-columns var(--dur-med) var(--ease); }
.app-main { min-width: 0; display: flex; flex-direction: column; }
/* `main` has auto side margins, which would size it to its content inside a flex column. */
.app-main > main { width: 100%; }
html { scroll-padding-top: var(--topbar-h); } /* keeps scrollIntoView targets clear of the sticky top bar */

/* Sidebar */
.sidebar {
  position: sticky; top: 0; align-self: start; z-index: 1100;
  display: flex; flex-direction: column; height: 100vh;
  background: var(--bg-surface); border-right: 1px solid var(--border);
  -webkit-app-region: drag;
}
.sidebar button { -webkit-app-region: no-drag; }
/* macOS traffic lights sit in the hidden-inset title bar; keep the brand clear of them. */
.side-drag { display: none; height: var(--topbar-h); flex: none; }
.desktop-app .side-drag { display: block; }
.side-brand { display: flex; align-items: center; gap: var(--sp-2); flex: none; padding: var(--sp-3) var(--sp-3); }
.brand-glyph { position: relative; flex-shrink: 0; display: grid; place-items: center; width: 24px; height: 24px; overflow: hidden; border-radius: var(--radius-sm); background: var(--kairos-navy); border: 1px solid var(--accent-cyan-border); }
.brand-glyph .brand-logo { display: block; width: 100%; height: 100%; border-radius: inherit; object-fit: cover; }
.brand-glyph svg { width: 14px; height: 14px; fill: var(--accent-cyan); }
.brand-text { display: flex; flex-direction: column; line-height: var(--lh-tight); }
.brand-title { color: var(--accent-cyan); font-size: var(--fs-body); font-weight: 700; letter-spacing: .14em; text-transform: uppercase; }
.brand-tag { margin-top: var(--sp-0); color: var(--text-muted); font-size: var(--fs-meta); font-weight: 500; }

.side-nav { flex: 1; min-height: 0; overflow-y: auto; padding: var(--sp-1) var(--sp-2) var(--sp-3); -webkit-app-region: no-drag; }
.nav-group + .nav-group { margin-top: var(--sp-3); }
.nav-group-label { padding: 0 var(--sp-2) var(--sp-1); color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .08em; text-transform: uppercase; }
.nav-item {
  position: relative; display: flex; align-items: center; gap: var(--sp-2); width: 100%; height: 28px; padding: 0 var(--sp-2);
  border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-secondary);
  font-size: var(--fs-body); font-weight: 500; text-align: left;
}
.nav-item + .nav-item { margin-top: 1px; }
.nav-item svg { flex: none; width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.nav-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* View shortcuts still work (listed in the shortcuts dialog and the command bar); the sidebar does not show them. */
.nav-item kbd { display: none; }
.nav-item:hover { background: var(--overlay-2); color: var(--text-highlight); }
.nav-item.active, .nav-item[aria-current="page"] { background: var(--bg-card-hover); color: var(--text-highlight); font-weight: 600; }
.nav-item.active::before, .nav-item[aria-current="page"]::before { content: ''; position: absolute; left: calc(-1 * var(--sp-2)); top: 5px; bottom: 5px; width: 2px; border-radius: var(--radius-full); background: var(--accent-cyan); }
.nav-item.active svg, .nav-item[aria-current="page"] svg { color: var(--accent-cyan); }

.side-status {
  display: flex; align-items: flex-start; gap: var(--sp-2); flex: none; width: calc(100% - 2 * var(--sp-2));
  margin: 0 var(--sp-2) var(--sp-2); padding: var(--sp-2);
  border: 1px solid var(--border); border-radius: var(--radius-sm); background: transparent; color: var(--text-secondary); text-align: left;
}
.side-status:hover { border-color: var(--border-hover); }
.status-dot { flex: none; width: 6px; height: 6px; margin-top: 5px; border-radius: 50%; background: var(--text-muted); }
.side-status[data-state="good"] .status-dot { background: var(--bullish); }
.side-status[data-state="warning"] .status-dot { background: var(--neutral); }
.side-status b { display: block; color: var(--text-main); font-size: var(--fs-meta); font-weight: 500; line-height: var(--lh-snug); }
.side-status small { display: block; margin-top: var(--sp-0); color: var(--text-muted); font-size: var(--fs-meta); line-height: var(--lh-snug); }
.side-status .backend-line { display: flex; align-items: center; gap: var(--sp-1); }
.side-status .backend-line::before { content: ""; flex: none; width: 6px; height: 6px; border-radius: 50%; background: var(--text-muted); }
.side-status .backend-line[data-state="ok"]::before { background: var(--bullish); }
.side-status .backend-line[data-state="degraded"]::before { background: var(--neutral); }
.side-status .backend-line[data-state="down"]::before { background: var(--bearish); }
.side-status .update-val { display: block; font: 500 var(--fs-meta) var(--font-mono); color: var(--text-secondary); }

/* Collapsed sidebar (shell/sidebar.ts toggles body.sidebar-collapsed) */
body.sidebar-collapsed .app-shell { grid-template-columns: var(--sidebar-w-collapsed) minmax(0, 1fr); }
body.sidebar-collapsed .nav-label, body.sidebar-collapsed .nav-group-label,
body.sidebar-collapsed .brand-text, body.sidebar-collapsed .side-status > :not(:first-child) { display: none; }
body.sidebar-collapsed .nav-item { justify-content: center; padding: 0; }
body.sidebar-collapsed .side-brand, body.sidebar-collapsed .side-nav { padding-left: var(--sp-2); padding-right: var(--sp-2); justify-content: center; }
body.sidebar-collapsed .nav-group + .nav-group { margin-top: var(--sp-2); border-top: 1px solid var(--border-subtle); padding-top: var(--sp-2); }
body.sidebar-collapsed .side-status { justify-content: center; }

/* Top bar */
.topbar {
  position: sticky; top: 0; z-index: 1000; flex: none;
  display: flex; align-items: center; gap: var(--sp-2); height: var(--topbar-h); padding: 0 var(--sp-4);
  background: var(--bg-surface); border-bottom: 1px solid var(--border);
  -webkit-app-region: drag;
}
.topbar button, .topbar a { -webkit-app-region: no-drag; }
#side-collapse { margin-right: var(--sp-1); }
.breadcrumb { display: flex; align-items: center; gap: var(--sp-2); min-width: 0; color: var(--text-muted); font-size: var(--fs-body); white-space: nowrap; }
.breadcrumb [aria-current="page"] { color: var(--text-highlight); font-weight: 600; }
.topbar-spacer { flex: 1; }
.world-clocks { display: flex; align-items: center; gap: var(--sp-3); margin-right: var(--sp-2); font-family: var(--font-mono); font-size: var(--fs-meta); color: var(--text-muted); }
.clock-item { display: flex; align-items: center; gap: var(--sp-1); }
.clock-item strong { color: var(--text-muted); font-family: var(--font-sans); font-size: var(--fs-meta); font-weight: 500; }
.clock-item .time-val { color: var(--text-secondary); font-weight: 500; }
.topbar .btn-secondary, .topbar .btn-icon { height: var(--control-h); min-height: var(--control-h); }
.topbar .btn-icon { width: var(--control-h); }
.shortcut-symbol { font-size: var(--fs-body); font-weight: 600; }

/* Page */
main { max-width: 1720px; margin: 0 auto; padding: var(--sp-4) var(--sp-5) var(--sp-5); }
.view-section { display: none; padding-bottom: var(--sp-5); }
.view-section.active { display: block; }

/* Page header: title, one muted line, actions on the right */
.section-top-bar { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: var(--sp-2) var(--sp-4); margin-bottom: var(--section-gap); padding-bottom: var(--sp-2); border-bottom: 1px solid var(--border); }
.section-top-bar:has(+ .data-source-strip:not(:empty)) { margin-bottom: var(--sp-2); }
.page-intro { max-width: 900px; }
.page-title { margin: 0; color: var(--text-highlight); font-size: var(--fs-h1); font-weight: var(--fw-page); line-height: var(--lh-tight); letter-spacing: -.01em; }
.page-title > i, .page-title > svg { display: none; }
.page-intro p, .page-subtitle { margin: var(--sp-1) 0 0; color: var(--text-muted); font-size: var(--fs-body); line-height: var(--lh-snug); }
.page-intro p + p { margin-top: var(--sp-0); font-size: var(--fs-meta); }
.section-top-bar .mc-meta, .section-top-bar time, .panel-actions .mc-meta { font-family: var(--font-sans); font-size: var(--fs-meta); color: var(--text-muted); }
/* "Updated …" stamps read as meta text, not as a badge */
.last-updated-badge { display: inline-flex; align-items: center; gap: var(--sp-1); color: var(--text-muted); font-size: var(--fs-meta); white-space: nowrap; user-select: none; }
.last-updated-badge .update-label { color: var(--text-muted); font-weight: 500; font-size: var(--fs-meta); }
.last-updated-badge .update-val { color: var(--text-secondary); font-family: var(--font-mono); font-size: var(--fs-meta); font-weight: 500; }
.section-top-bar > .last-updated-badge { margin-top: var(--sp-1); }
/* A page's own Refresh is an icon button with a hairline, so it reads as a control */
.section-top-bar .btn-icon { border-color: var(--border-hover); }

/* Operational feedback line under the top bar */
.operation-status {
  display: none; align-items: center; gap: var(--sp-2);
  margin-bottom: var(--sp-3); padding: var(--sp-2) var(--sp-3);
  border: 1px solid var(--accent-cyan-border); border-radius: var(--radius-sm); background: var(--accent-cyan-bg);
  color: var(--accent-cyan); font-size: var(--fs-body); font-weight: 500; animation: slideDown .2s ease;
}
.operation-status:not(:empty) { display: flex; }

/* Command bar (shell/command-bar.ts) */
.cmdk { position: fixed; inset: 0; z-index: 1000; display: flex; justify-content: center; align-items: flex-start; padding-top: 12vh; background: var(--scrim); }
.cmdk[hidden] { display: none; }
.cmdk-box { width: min(560px, 92vw); padding: var(--sp-2); background: var(--bg-card-solid); border: 1px solid var(--border-hover); border-radius: var(--radius-card); box-shadow: var(--shadow-pop); }
.cmdk-box input { width: 100%; padding: var(--sp-2) var(--sp-3); font-size: var(--fs-value); border-radius: var(--radius-control); border: 1px solid var(--border); background: transparent; color: inherit; }
.cmdk-box ul { list-style: none; margin: var(--sp-2) 0 0; padding: 0; max-height: 50vh; overflow: auto; }
.cmdk-box li { padding: var(--sp-1) var(--sp-2); border-radius: var(--radius-control); font-size: var(--fs-body); cursor: pointer; }
.cmdk-box li small, .cmdk-box small, .cmdk-box .mc-meta { margin-right: var(--sp-2); color: var(--text-muted); font-size: var(--fs-meta); }
.cmdk-box li[aria-selected="true"] { background: var(--accent-tint-3); }
.cmdk-empty { padding: var(--sp-4) var(--card-pad); color: var(--text-muted); font-size: var(--fs-body); text-align: center; }

@media (max-width: 900px) {
  .app-shell { grid-template-columns: var(--sidebar-w-collapsed) minmax(0, 1fr); }
  .side-brand { justify-content: center; padding: var(--sp-3) 0; }
  .side-brand .brand-text, .nav-group-label, .nav-label, .status-text { display: none; }
  .side-nav { padding: var(--sp-2) var(--sp-2) var(--sp-3); }
  .nav-group + .nav-group { margin-top: var(--sp-2); padding-top: var(--sp-2); border-top: 1px solid var(--border); }
  .nav-item { justify-content: center; padding: 0; }
  .side-status { width: 32px; margin: 0 var(--sp-2) var(--sp-2); padding: var(--sp-2) 0; justify-content: center; }
  .status-dot { margin-top: 0; }
  .world-clocks .clock-item:not(:first-child) { display: none; }
  main { padding: var(--sp-4) var(--sp-3) var(--sp-5); }
}
@media (max-width: 520px) {
  #refresh span { display: none; }
  #refresh { width: var(--control-h); padding: 0; }
  .brand-tag { font-size: var(--fs-micro); }
}
```

- [ ] **Step 6: Write the components source**

Create `.local/ui-b1/new/30-components.css`. Old class names are listed on each shared rule, so no TypeScript changes in this phase:

```css
/* ==========================================================================
   SHARED COMPONENTS (B1). Every view uses these; view partials (40+) only add
   layout specific to that view. Older class names are listed on the shared rule
   so markup can migrate view by view.
   1 panel  2 tabs  3 toolbar  4 buttons  5 fields  6 tags  7 stat strip
   8 data table  9 notice  + figures, states, popovers
   ========================================================================== */

/* 1 · Panel: flat, hairline, 32px header */
.panel, .card, .kpi-card, .home-tile, .detail-panel, .playbook-section, .ta-chart-panel, .ta-insights-panel {
  background: var(--bg-card); border: 1px solid var(--border); border-radius: var(--radius-card); box-shadow: none;
}
.panel { margin-bottom: var(--card-gap); overflow: hidden; }
.panel .panel { border-color: var(--border-subtle); }
.view-section > .panel + .panel, .view-section > section + section { margin-top: 0; }
.panel-header, .ta-panel-heading {
  display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3);
  min-height: var(--panel-head-h); padding: var(--sp-1) var(--card-pad);
  background: transparent; border-bottom: 1px solid var(--border);
}
.panel-title, .panel-header h3, .ta-panel-heading h3 { display: flex; align-items: center; gap: var(--sp-2); margin: 0; color: var(--text-highlight); font-size: var(--fs-value); font-weight: var(--fw-value); line-height: var(--lh-snug); letter-spacing: 0; }
.ta-panel-heading span, .panel-header > span:last-child:not(:first-child) { color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .06em; text-transform: uppercase; }
.panel-subtitle { margin-top: var(--sp-0); color: var(--text-muted); font-size: var(--fs-meta); }
.panel-body { padding: var(--card-pad); }
/* Content rendered straight into a panel gets the standard padding; tables inside run edge to edge. */
.panel > [id$="-content"] { display: flex; flex-direction: column; gap: var(--sp-2); padding: var(--card-pad); }
.panel > [id$="-content"] > p, .panel > [id$="-content"] > .fx-note, .panel > [id$="-content"] > .accuracy-note { margin: 0; }
.panel > [id$="-content"] > .table-wrap, .panel > [id$="-content"] > table, .panel > [id$="-content"] > .fx-table-wrap { margin: 0 calc(-1 * var(--card-pad)); }
.panel > [id$="-content"] > button, .panel > [id$="-content"] > .btn-secondary { align-self: flex-start; }
.table-scroll { position: relative; width: 100%; overflow-x: auto; overflow-y: visible; -webkit-overflow-scrolling: touch; }
.panel-details { margin-top: var(--sp-3); }
.panel-details summary { cursor: pointer; font-size: var(--fs-body); font-weight: 600; }
.section-subtitle { margin: var(--sp-4) 0 var(--sp-2); color: var(--text-highlight); font-size: var(--fs-value); font-weight: 600; }

/* 2 · Tabs: underline, no container box (shell/tabs.ts fills every [data-tablist] with .view-tab buttons) */
.view-tabs, [data-tablist], .tab-bar {
  position: sticky; top: var(--topbar-h); z-index: 20;
  display: flex; flex-wrap: wrap; gap: 0 var(--sp-4); margin: 0 0 var(--card-gap); padding: 0;
  background: var(--bg); border: 0; border-bottom: 1px solid var(--border); border-radius: 0; box-shadow: none;
}
.view-tab, [data-tablist] button, .tab-bar button {
  min-height: 30px; padding: 0; margin-bottom: -1px;
  border: 0; border-bottom: 2px solid transparent; border-radius: 0; background: transparent;
  color: var(--text-muted); font: 500 var(--fs-body)/1 var(--font-sans); cursor: pointer;
}
.view-tab:hover, [data-tablist] button:hover, .tab-bar button:hover { color: var(--text-highlight); background: transparent; }
.view-tab.active, .view-tab[aria-selected="true"], [data-tablist] button[aria-selected="true"], .tab-bar button[aria-selected="true"] { color: var(--text-highlight); border-bottom-color: var(--accent-cyan); box-shadow: none; background: transparent; }
.view-tab:focus-visible { outline: 2px solid var(--border-focus); outline-offset: 2px; }
.tab-hidden { display: none !important; }
.view-section[data-tabs] .cockpit-grid { display: block; margin-bottom: 0; }
.view-section[data-tabs] [data-tab] + [data-tab] { margin-top: 0; }

/* 3 · Toolbar: one wrapping row of controls, no surrounding box */
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); margin-bottom: var(--card-gap); }
.segmented { display: inline-flex; border: 1px solid var(--border-hover); border-radius: var(--radius-control); overflow: hidden; }
.segmented > button { min-height: calc(var(--control-h) - 2px); padding: 0 var(--sp-2); border: 0; border-radius: 0; background: transparent; color: var(--text-secondary); font-size: var(--fs-body); }
.segmented > button + button { border-left: 1px solid var(--border); }
.segmented > button[aria-pressed="true"], .segmented > button.active { background: var(--bg-card-hover); color: var(--text-highlight); }

/* 4 · Buttons: primary, secondary, ghost, link; icon and small variants */
.btn-primary, .btn-secondary, .btn-ghost, .btn-icon, .btn {
  display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-1);
  min-height: var(--control-h); padding: 0 var(--sp-3);
  border: 1px solid transparent; border-radius: var(--radius-control);
  font-size: var(--fs-body); font-weight: 500; line-height: var(--lh-tight); white-space: nowrap; box-shadow: none;
}
.btn-primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 600; }
.btn-primary:hover:not(:disabled) { filter: brightness(1.1); }
.btn-secondary, .btn { background: transparent; border-color: var(--border-hover); color: var(--text-main); }
.btn-secondary:hover:not(:disabled), .btn:hover:not(:disabled) { background: var(--overlay-2); border-color: var(--text-faint); color: var(--text-highlight); }
.btn-ghost { background: transparent; color: var(--text-secondary); }
.btn-ghost:hover:not(:disabled) { background: var(--overlay-2); color: var(--text-highlight); }
.btn-icon { width: var(--control-h); padding: 0; background: transparent; border-color: transparent; color: var(--text-secondary); }
.btn-icon:hover:not(:disabled) { background: var(--overlay-2); color: var(--text-highlight); }
.btn-sm { min-height: 22px; padding: 0 var(--sp-2); font-size: var(--fs-meta); }
.btn-primary svg, .btn-secondary svg, .btn-ghost svg, .btn-icon svg { width: 14px; height: 14px; }
.btn-link, .details-toggle { display: inline-flex; align-items: center; gap: var(--sp-1); padding: 0; background: none; border: 0; color: var(--accent-cyan); font: 500 var(--fs-body)/1.3 var(--font-sans); cursor: pointer; }
.btn-link:hover, .details-toggle:hover { text-decoration: underline; }
.details-toggle { margin: var(--sp-1) 0 0; }
.details-toggle:focus-visible { outline: 2px solid var(--border-focus); outline-offset: 2px; border-radius: var(--radius-xs); }

/* 5 · Fields */
input:not([type="checkbox"]):not([type="radio"]):not([type="range"]), select, textarea {
  min-height: var(--control-h); padding: 0 var(--sp-2);
  background: var(--bg-inset); border: 1px solid var(--border-hover); border-radius: var(--radius-control);
  color: var(--text-highlight); font-size: var(--fs-body);
  transition: border-color var(--dur-fast) var(--ease), box-shadow var(--dur-fast) var(--ease);
}
textarea { padding: var(--sp-1) var(--sp-2); }
input:not([type="checkbox"]):not([type="radio"]):focus, select:focus, textarea:focus { border-color: var(--border-focus); box-shadow: 0 0 0 2px var(--accent-tint-2); }
input::placeholder, textarea::placeholder { color: var(--text-muted); opacity: 1; }
.view-section label { gap: var(--sp-1); color: var(--text-muted); font-size: var(--fs-label); font-weight: var(--fw-label); }
/* A search field is one control: the wrapper draws no second box around the input. */
.search-input-box { display: inline-flex; align-items: center; gap: var(--sp-1); min-height: 0; padding: 0; background: transparent; border: 0; border-radius: 0; }
.search-input-box input { font-size: var(--fs-body); }
.is-collapsible:not(.is-open) { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; padding-bottom: 0; margin-bottom: 0; }

/* 6 · Tag: one look, tones by data-state / tone classes. Tinted, borderless, 3px radius. */
.badge, .badge-pill, .kpi-pill, .source-status, .playbook-bias, .regime-badge, .ta-feed-badge, .status-badge, .impact-badge, .tag, .pill, .fx-chip {
  display: inline-flex; align-items: center; gap: var(--sp-1); width: fit-content; max-width: 100%;
  padding: 1px var(--sp-1); border: 0; border-radius: var(--radius-tag);
  background: var(--overlay-2); color: var(--text-secondary);
  font: 600 var(--fs-label)/var(--lh-snug) var(--font-sans); letter-spacing: 0; text-transform: none; white-space: nowrap;
}
.source-status { white-space: normal; }
.tag-up, .source-status[data-state="good"], .ta-feed-badge[data-state="live"], .fx-chip[data-state="ok"] { background: var(--bullish-bg); color: var(--bullish); }
.tag-down, .ta-feed-badge[data-state="stale"], .fx-chip[data-state="error"] { background: var(--bearish-bg); color: var(--bearish); }
.tag-warn, .source-status[data-state="warning"], .fx-chip[data-state="warning"], .fx-chip[data-state="warn"], .fx-chip[data-state="interim"], .ta-feed-badge[data-state="offline"] { background: var(--neutral-bg); color: var(--neutral); }
.tag-accent, .source-status[data-state="manual"] { background: var(--accent-cyan-bg); color: var(--accent-cyan); }
.src-tag { display: inline-block; margin-left: var(--sp-1); padding: 0 var(--sp-1); border-radius: var(--radius-xs); background: var(--overlay-2); color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .03em; text-transform: uppercase; vertical-align: 1px; }
.src-tag[data-interim] { background: var(--neutral-bg); color: var(--neutral); }

/* 7 · Stat strip: key figures in one bordered row of equal cells */
.stat-strip { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); margin: 0 0 var(--card-gap); border: 1px solid var(--border); border-radius: var(--radius-card); background: var(--bg-card); }
.stat-strip > * { display: flex; flex-direction: column; gap: var(--sp-0); min-width: 0; padding: var(--sp-2) var(--sp-3); border-left: 1px solid var(--border); }
.stat-strip > :first-child { border-left: 0; }
.stat-label, .stat-strip dt { color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }
.stat-value, .stat-strip dd { margin: 0; color: var(--text-highlight); font: 600 var(--fs-kpi)/var(--lh-tight) var(--font-num); font-feature-settings: var(--num-features); }
.stat-sub { color: var(--text-muted); font-size: var(--fs-meta); }
/* Older stat blocks take the same flat look until their view is migrated */
.stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: var(--card-gap); margin-bottom: var(--card-gap); }
.fx-hero { display: flex; flex-direction: column; gap: var(--sp-0); margin: 0; padding: var(--sp-2) var(--sp-3); border: 1px solid var(--border); border-radius: var(--radius-card); background: var(--bg-card); }
.fx-hero > span { color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }
.fx-hero > strong { color: var(--text-highlight); font: 600 var(--fs-kpi)/var(--lh-tight) var(--font-num); }
.fx-hero > small, .kpi-sub { color: var(--text-muted); font-size: var(--fs-meta); }
.kpi-grid { gap: var(--card-gap); margin-bottom: var(--card-gap); }
.kpi-card { padding: var(--card-pad); }
.kpi-card::before { display: none; }
.kpi-label { color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }
.kpi-label-row { flex-wrap: wrap; gap: var(--sp-2); align-items: flex-start; }
.kpi-value-row { min-height: 0; margin: var(--sp-1) 0 var(--sp-2); }
.kpi-value { color: var(--text-highlight); font: 600 var(--fs-display)/var(--lh-tight) var(--font-num); letter-spacing: -.01em; }
.kpi-value.is-text { font-family: var(--font-sans); font-size: var(--fs-title); line-height: var(--lh-snug); }
.kpi-desc { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; margin-top: 0; color: var(--text-secondary); font-size: var(--fs-body); line-height: var(--lh-body); }

/* 8 · Data table: 28px rows, header band, hairline rows, figures right-aligned in mono */
body .view-section table { border-collapse: collapse; font-size: var(--fs-body); font-variant-numeric: tabular-nums; }
body .view-section table th,
.fx-table th, .accuracy-table th, .indicators-table th, .ed-table th, .scorecard-table th, .cal-table th {
  padding: var(--cell-pad-y) var(--cell-pad-x); background: var(--bg-surface); border-bottom: 1px solid var(--border);
  color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .05em; text-transform: uppercase;
  line-height: var(--lh-snug); text-align: left; vertical-align: bottom; white-space: nowrap;
}
body .view-section table td,
.fx-table td, .accuracy-table td, .indicators-table td, .ed-table td, .scorecard-table td {
  height: var(--row-h); padding: var(--cell-pad-y) var(--cell-pad-x); border-bottom: 1px solid var(--border-subtle);
  font-size: var(--fs-body); line-height: var(--lh-snug); vertical-align: middle;
}
body .view-section table tbody tr:hover td, .cal-row:hover { background: var(--row-hover); }
body .view-section table td small, body .view-section table td .sub, td small { display: block; color: var(--text-muted); font-size: var(--fs-meta); }
td.num, th.num, td[data-align="right"], body .view-section table .is-num { text-align: right; white-space: nowrap; }
td.num, body .view-section table .is-num { font-family: var(--font-num); font-feature-settings: var(--num-features); }

/* 9 · Notice: one line, warn colour; at most one per panel */
.notice, .fx-warn, .accuracy-note, .fx-note { color: var(--neutral); font-size: var(--fs-meta); line-height: var(--lh-snug); }
.notice::before { content: '▲ '; font-size: var(--fs-micro); }
.data-source-strip { margin: 0 0 var(--card-gap); color: var(--text-muted); font-size: var(--fs-meta); line-height: var(--lh-snug); }
.data-source-strip:empty { display: none; }
.data-source-strip[data-state="warning"] { color: var(--neutral); }
.cite-list { margin: var(--sp-2) 0; padding-left: var(--sp-4); font-size: var(--fs-meta); line-height: var(--lh-body); }
.cite-list small { margin-left: var(--sp-1); color: var(--text-muted); }

/* Figures: sparklines and change arrows (direction by shape and colour) */
.spark { display: block; flex-shrink: 0; overflow: visible; color: var(--accent-cyan); }
.spark-line { fill: none; stroke: var(--accent-text); stroke-width: 1.4; stroke-linejoin: round; stroke-linecap: round; }
.spark-area { fill: var(--accent-tint-1); stroke: none; }
.spark-dot { fill: var(--accent-text); }
.spark[data-dir="up"] .spark-line { stroke: var(--bullish); }
.spark[data-dir="up"] .spark-dot { fill: var(--bullish); }
.spark[data-dir="down"] .spark-line { stroke: var(--bearish); }
.spark[data-dir="down"] .spark-dot { fill: var(--bearish); }
.spark-empty { display: inline-block; width: 96px; height: 1px; background: var(--border); }
.chg { display: inline-flex; align-items: center; gap: var(--sp-1); font-family: var(--font-num); font-weight: 500; font-variant-numeric: tabular-nums; }
.chg span { font-size: var(--fs-micro); }
.chg[data-dir="up"] { color: var(--bullish); } .chg[data-dir="down"] { color: var(--bearish); }
.chg[data-dir="flat"], .chg[data-dir="na"] { color: var(--text-muted); }
.value-sub .chg { font-size: var(--fs-meta); }
.kchart text { fill: var(--text-muted); font-family: var(--font-num); }
.kchart-tip { fill: var(--bg-card-solid); stroke: var(--border-hover); }
.kchart-tip-text { fill: var(--text-highlight); font-size: var(--fs-meta); font-weight: 600; font-family: var(--font-num); }

/* States: unavailable, empty, loading, error, offline */
.is-unavailable, .cal-empty-dash { color: var(--text-muted); font-style: italic; font-weight: var(--fw-meta); }
.unavailable { padding: var(--sp-4) var(--card-pad); color: var(--text-muted); font-size: var(--fs-body); text-align: center; }
.ta-empty, .alert-empty, .gold-driver-empty, .ta-insights-empty {
  padding: var(--sp-4); border: 1px dashed var(--border); border-radius: var(--radius-control); background: transparent; color: var(--text-muted); text-align: center;
}
.panel [id$="-content"]:empty, .skeleton {
  min-height: 96px; margin: var(--sp-3); border-radius: var(--radius-control);
  background: linear-gradient(90deg, var(--overlay-1) 0%, var(--overlay-3) 40%, var(--overlay-1) 80%) 0 0 / 200% 100%, var(--overlay-1);
  animation: kairos-shimmer 1.4s ease-in-out infinite;
}
@keyframes kairos-shimmer { from { background-position: 100% 0; } to { background-position: -100% 0; } }
.state-error { display: flex; align-items: center; gap: var(--sp-2); margin: var(--sp-2) 0; padding: var(--sp-2) var(--sp-3); border: 1px solid var(--bearish-border); border-radius: var(--radius-control); background: var(--bearish-bg); color: var(--text-main); font-size: var(--fs-body); }
.state-error p { flex: 1; margin: 0; }
.state-error-icon { display: grid; place-items: center; flex-shrink: 0; width: 16px; height: 16px; border-radius: var(--radius-full); background: var(--bearish); color: var(--bg); font-size: var(--fs-micro); font-weight: 800; }
.offline-banner { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); margin: 0 0 var(--sp-3); padding: var(--sp-2) var(--sp-3); border: 1px solid var(--neutral-border); border-radius: var(--radius-control); background: var(--neutral-bg); color: var(--text-main); font-size: var(--fs-body); }
.offline-banner[hidden] { display: none; }
.feed-retry { margin-left: auto; }
.feed-retry[hidden] { display: none; }

/* Popovers and tooltips */
[class*="tooltip"] { background: var(--bg-card-solid); border: 1px solid var(--border-hover); border-radius: var(--radius-control); color: var(--text-main); box-shadow: var(--shadow-pop); }
```

- [ ] **Step 7: Write the flattened Overview hero block**

Create `.local/ui-b1/new/40-overview-hero.css` (`fold.py` appends it to `40-overview.css`; it replaces the hero rules of `90-v17-design` and `95-v18-identity` without glows):

```css

/* Overview hero: gold call, status tiles, headline indicators (features/overview/home-strip.ts) */
.home-strip { display: grid; grid-template-columns: minmax(260px, 1fr) minmax(0, 2.4fr); gap: var(--card-gap); margin: 0 0 var(--card-gap); }
.home-strip:empty { display: none; }
.hero-gold { display: flex; flex-direction: column; gap: var(--sp-1); padding: var(--card-pad); background: var(--bg-card); border: 1px solid var(--border); border-radius: var(--radius-card); }
.hero-gold-call { margin: var(--sp-1) 0; color: var(--text-highlight); font-size: var(--fs-hero); font-weight: 700; letter-spacing: -.02em; line-height: 1; }
.hero-gold[data-call="long"] .hero-gold-call { color: var(--bullish); }
.hero-gold[data-call="cash"] .hero-gold-call { color: var(--neutral); }
.hero-gold-call.is-unavailable { color: var(--text-muted); font-size: var(--fs-title); }
.hero-gold-rule { color: var(--text-main); font-size: var(--fs-value); font-weight: 600; }
.hero-gold-desc { flex: 1; color: var(--text-secondary); font-size: var(--fs-body); line-height: var(--lh-body); }
.hero-gold-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--sp-2); margin: var(--sp-2) 0; }
.hero-gold-stats dt { color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }
.hero-gold-stats dd { color: var(--text-highlight); font: 600 var(--fs-value) var(--font-num); }
.hero-gold .btn-sm { align-self: flex-start; }
.hero-side { display: flex; flex-direction: column; gap: var(--card-gap); min-width: 0; }
.hero-status { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--card-gap); }
.hero-kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--card-gap); }
.home-tile { position: relative; display: flex; flex-direction: column; gap: var(--sp-0); min-height: 0; padding: var(--sp-2) var(--sp-3); overflow: hidden; }
.home-tile[data-state="warn"] { box-shadow: inset 2px 0 0 var(--neutral); }
.home-tile-label { overflow: hidden; color: var(--text-muted); font-size: var(--fs-micro); font-weight: 600; letter-spacing: .04em; text-transform: uppercase; white-space: nowrap; text-overflow: ellipsis; }
.home-tile-value { overflow: hidden; color: var(--text-highlight); font: 600 var(--fs-kpi)/var(--lh-tight) var(--font-num); white-space: nowrap; text-overflow: ellipsis; }
.home-tile-value small { color: var(--text-muted); font-size: var(--fs-meta); font-weight: 500; }
.home-tile-meta { overflow: hidden; color: var(--text-secondary); font-size: var(--fs-meta); white-space: nowrap; text-overflow: ellipsis; }
.home-tile-meta .muted { color: var(--text-muted); font-weight: 500; }
.home-tile-row { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-2); min-width: 0; }
.mover-name { overflow: visible; font-size: var(--fs-body); font-weight: 600; line-height: var(--lh-snug); white-space: normal; }
.kpi-hero-row { display: flex; align-items: flex-end; justify-content: space-between; gap: var(--sp-2); margin: var(--sp-1) 0; }
.kpi-hero-value { color: var(--text-highlight); font: 600 var(--fs-kpi)/1.1 var(--font-num); }
.kpi-hero-value small { margin-left: var(--sp-0); color: var(--text-muted); font-size: var(--fs-meta); }
@media (max-width: 1280px) { .home-strip { grid-template-columns: 1fr; } .hero-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
```

- [ ] **Step 8: Write the fold script**

Create `.local/ui-b1/fold.py`. It reads the original partials from `git HEAD`, so it is safe to re-run after `git checkout -- electron/ui/styles && git clean -f electron/ui/styles`. Every cut asserts the text it expects:

```python
"""Phase 1 layer fold for the dense B1 redesign.

Rebuilds electron/ui/styles/ from the committed partials (git HEAD) plus the hand-written
00-tokens, 10-base, 20-shell and 30-components in NEW_DIR:
  * the shared rules of 10-base-brand, 20-shell-layout, 30-panels, 61, 70, 80, 90, 95 and the
    top of 60 are replaced by 10/20/30;
  * their view-specific rules move, unchanged unless noted, into the view partials
    (40-overview, 41-fx-matrix, 42-indicators, 43-calendar-analysis, 44-markets-trading,
    45-review, 50-toasts-alerts);
  * rules in view partials that re-style a shared component are deleted.
Every cut asserts the text it expects, so a drifted source fails loudly instead of silently.

usage: python3 fold.py <repo root> <NEW_DIR>
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(sys.argv[1]).resolve()
NEW = pathlib.Path(sys.argv[2]).resolve()
STYLES = ROOT / 'electron' / 'ui' / 'styles'
REL = 'electron/ui/styles/'


def original(name):
    return subprocess.run(['git', '-C', str(ROOT), 'show', f'HEAD:{REL}{name}'], check=True,
                          capture_output=True, text=True).stdout


OLD = {n: original(n) for n in [
    '10-base-brand.css', '20-shell-layout.css', '30-panels.css', '40-overview.css', '41-fx-matrix.css',
    '42-indicators.css', '43-calendar-analysis.css', '50-toasts-alerts.css', '60-workspace-controls.css',
    '61-badges-scorecard.css', '70-readability-v2.css', '80-components.css', '90-v17-design.css',
    '95-v18-identity.css']}


def lines(name, a, b, first):
    """Lines a..b (1-based, inclusive) of an original partial; line a must start with `first`."""
    ls = OLD[name].splitlines(keepends=True)
    assert ls[a - 1].startswith(first), (name, a, ls[a - 1][:80])
    return ''.join(ls[a - 1:b])


def drop(text, selector):
    """Remove exactly one multi-line top-level rule `selector {\n ... \n}`."""
    pattern = re.compile(r'\n' + re.escape(selector) + r' \{\n.*?\n\}\n', re.S)
    text, n = pattern.subn('\n', text)
    assert n == 1, (selector, n)
    return text


def sub(text, old, new):
    assert text.count(old) == 1, (old[:80], text.count(old))
    return text.replace(old, new)


def section(title):
    return f'\n/* {title} */\n'


# ---- 40-overview: drop component re-styles, tighten spacing, take the overview rules from the old layers
o = OLD['40-overview.css']
for sel in ['.kpi-card', '.kpi-card:hover', '.kpi-card::before', '.kpi-label', '.kpi-pill', '.kpi-value', '.kpi-sub',
            '.kpi-meter-track', '.kpi-meter-fill', '.kpi-desc', '.regime-badge', '.search-input-box',
            '.search-input-box input', '.scorecard-table th', '.scorecard-table td', '.playbook-bias']:
    o = drop(o, sel)
o = sub(o, '  grid-template-columns: repeat(4, 1fr);\n  gap: var(--sp-4);\n  margin-bottom: var(--sp-5);',
        '  grid-template-columns: repeat(4, 1fr);\n  gap: var(--card-gap);\n  margin-bottom: var(--card-gap);')
o = sub(o, '  grid-template-columns: 1.1fr 1.5fr;\n  gap: var(--sp-5);\n  margin-bottom: var(--sp-5);',
        '  grid-template-columns: 1.1fr 1.5fr;\n  gap: var(--card-gap);\n  margin-bottom: var(--card-gap);')
o = sub(o, '.playbook-section {\n  background: var(--bg-card);\n  backdrop-filter: none;\n  -webkit-backdrop-filter: none;\n'
           '  border: 1px solid var(--border-card);\n  border-radius: var(--radius-lg);\n  padding: var(--sp-5);\n'
           '  box-shadow: var(--shadow-md);\n}',
        '.playbook-section {\n  padding: var(--card-pad);\n}')
o = sub(o, '  box-shadow: 0 0 8px var(--accent-cyan);\n', '')
o = sub(o, '  height: 330px;\n', '  height: 300px;\n')
o += lines('60-workspace-controls.css', 48, 51, '/* Score meter')
o += lines('60-workspace-controls.css', 55, 55, '.playbook-card h4')
o += section('Scorecard: one line per driver, calculation on demand')
o += lines('61-badges-scorecard.css', 33, 33, '.scorecard-table th.sc-num')
o += lines('61-badges-scorecard.css', 35, 38, '.scorecard-table .scorecard-group-row td')
o += lines('61-badges-scorecard.css', 40, 51, '.scorecard-table .score-bar-wrap')
o += section('Regime chart')
o += '#quadrant-chart { min-height: 360px; }\n'
o += section('Briefing and scorecard method')
o += lines('70-readability-v2.css', 113, 113, '.cockpit-grid > .panel')
o += lines('70-readability-v2.css', 115, 122, '.scorecard-method').replace('var(--sp-5)', 'var(--card-pad)')
o += '\n' + lines('70-readability-v2.css', 143, 161, '/* Market context')
o += '\n' + lines('70-readability-v2.css', 197, 217, '/* Event-day view')
o += (NEW / '40-overview-hero.css').read_text()

# ---- 41-fx-matrix: FX scorecards, pair gaps and central-bank table from the old layers
f = OLD['41-fx-matrix.css']
f += '\n' + lines('70-readability-v2.css', 219, 225, '/* ---- FX strength')
f += lines('70-readability-v2.css', 228, 231, '.fx-table td small')
f += lines('70-readability-v2.css', 234, 234, '.fx-inputs')
f += lines('70-readability-v2.css', 240, 242, '.fx-notes')
f += lines('70-readability-v2.css', 247, 257, '.fx-pairs')
f += lines('60-workspace-controls.css', 53, 53, '.exo-grid')
f += section('Central-bank table')
f += lines('90-v17-design.css', 144, 148, '.fx-cb-table { table-layout')
f += 'body .view-section .fx-cb-table td, body .view-section .fx-cb-table th { white-space: normal; text-align: left; overflow-wrap: anywhere; }\n'
f += lines('90-v17-design.css', 151, 151, '.fx-cb-table td small')
f += section('Cells that lay out chips must grow with their content')
f += lines('80-components.css', 70, 71, 'body .view-section table td.fx-inputs')

# ---- 42-indicators: indicator table and forecast section rules from the top of 60
i = OLD['42-indicators.css']
i += section('Indicator names, forecast section, filters')
i += lines('60-workspace-controls.css', 58, 66, '.indicator-name-btn')
i += '.forecast-section .forecast-header h3 { font-size: var(--fs-title); font-weight: 600; }\n'
i += lines('60-workspace-controls.css', 68, 68, '.filters-strip .filter-btn')

# ---- 43-calendar-analysis + 40-overview: split the responsive rules at the top of 60
c = OLD['43-calendar-analysis.css']
c += '\n' + lines('61-badges-scorecard.css', 53, 58, '/* Calendar: long explanation')
media = {'40': {}, '43': {}}
current = None
for line in lines('60-workspace-controls.css', 72, 117, '@media (max-width: 1320px)').splitlines():
    if line.startswith('@media'):
        current = line.removesuffix(' {')
        continue
    if not line.startswith('  '):
        continue
    if any(k in line for k in ('calendar', 'modal', 'banner', 'citation')):
        media['43'].setdefault(current, []).append(line)
    elif any(k in line for k in ('kpi-', 'whatif', 'scorecard-search', 'observatory-toolbar')):
        media['40'].setdefault(current, []).append(line)
for key, blocks in media.items():
    out = ''.join(f'{q} {{\n' + '\n'.join(body) + '\n}\n' for q, body in blocks.items())
    if key == '40':
        o += section('Responsive') + out
    else:
        c += section('Responsive') + out

# ---- 44-markets-trading (new): news, brief, journal and sizing forms
m = '/* --------------------------------------------------------------------------\n   MARKETS & NEWS, TRADING DESK\n   -------------------------------------------------------------------------- */\n'
m += lines('70-readability-v2.css', 260, 271, '.news-list {').replace(
    '.brief-text { line-height: var(--lh-body); font-size: var(--fs-value); }',
    '.brief-text { line-height: var(--lh-prose); font-size: var(--fs-prose); }')
m += lines('80-components.css', 54, 54, '.jr-form, .workspace-fields')
m += lines('80-components.css', 76, 77, '.news-impact')

# ---- 45-review (new): analytics heatmap, model cards, key form
r = '/* --------------------------------------------------------------------------\n   ACCURACY ANALYTICS, RISK & MODELS\n   -------------------------------------------------------------------------- */\n'
r += lines('80-components.css', 88, 92, '.heatmap td.heat-cell')
r += lines('80-components.css', 94, 103, '/* v12 risk & models */')

# ---- 50-toasts-alerts: alert center from 70, toast without !important
a = OLD['50-toasts-alerts.css']
a += '\n' + lines('70-readability-v2.css', 170, 195, '/* Alert center').replace(
    'top: 52px;', 'top: calc(var(--topbar-h) + var(--sp-2));')
a += '.quantra-toast { background: var(--bg-surface); border-radius: var(--radius-md); }\n'

# ---- 60-workspace-controls: shared block and generic overrides go; view rules stay
w = OLD['60-workspace-controls.css'].splitlines(keepends=True)
assert w[1].startswith('   WORKSPACE HIERARCHY & SHARED CONTROLS'), w[1]
assert w[118].startswith('/* Gold technical analysis */'), w[118]
for n, first in [(129, '.ta-panel-heading {'), (130, '.ta-panel-heading h3'), (131, '.ta-panel-heading span'),
                 (142, '.ta-feed-badge {'), (143, '.ta-feed-badge[data-state=live]'), (144, '.ta-feed-badge[data-state=stale]'),
                 (158, '.data-source-strip {'), (159, '.data-source-strip:empty'), (160, '.data-source-strip[data-state="warning"]'),
                 (162, '.source-status {'), (163, '.source-status[data-state="warning"]'), (164, '.source-status[data-state="good"]')]:
    assert w[n - 1].startswith(first), (n, w[n - 1][:60])
keep = [ln for idx, ln in enumerate(w, 1) if idx >= 119 and idx not in
        {129, 130, 131, 142, 143, 144, 158, 159, 160, 162, 163, 164}]
w = ('/* --------------------------------------------------------------------------\n'
     '   GOLD TECHNICAL ANALYSIS, BRIEFING, PROVENANCE & WORKSPACE\n'
     '   -------------------------------------------------------------------------- */\n') + ''.join(keep)

# ---- write
for name in ['10-base-brand.css', '20-shell-layout.css', '30-panels.css', '61-badges-scorecard.css',
             '70-readability-v2.css', '80-components.css', '90-v17-design.css', '95-v18-identity.css']:
    (STYLES / name).unlink()
for name in ['00-tokens.css', '10-base.css', '20-shell.css', '30-components.css']:
    (STYLES / name).write_text((NEW / name).read_text())
outputs = {'40-overview.css': o, '41-fx-matrix.css': f, '42-indicators.css': i, '43-calendar-analysis.css': c,
           '44-markets-trading.css': m, '45-review.css': r, '50-toasts-alerts.css': a, '60-workspace-controls.css': w}
for name, text in outputs.items():
    (STYLES / name).write_text(text)
for p in STYLES.glob('*.css'):
    text = p.read_text()
    assert text.count('{') == text.count('}'), (p.name, text.count('{'), text.count('}'))
print('styles:', ' '.join(sorted(p.name for p in STYLES.glob('*.css'))))
print('!important left:', sum(p.read_text().count('!important') for p in STYLES.glob('*.css')))
```

- [ ] **Step 9: Run the fold**

Run: `$PY .local/ui-b1/fold.py . .local/ui-b1/new`
Expected:

```
styles: 00-tokens.css 10-base.css 20-shell.css 30-components.css 40-overview.css 41-fx-matrix.css 42-indicators.css 43-calendar-analysis.css 44-markets-trading.css 45-review.css 50-toasts-alerts.css 60-workspace-controls.css
!important left: 4
```

(Four occurrences on two lines: reduced motion and `.tab-hidden`.)

- [ ] **Step 10: Run the checks to verify they pass**

Run: `$PY .local/ui-b1/check_phase1.py . css`
Expected: `PASS: phase 1 css checks`

- [ ] **Step 11: Run the gates**

```bash
npm run test:renderer          # expect exit 0; 9 PASS/ok lines
npm run lint                   # expect exit 0 (warnings only)
npm run lint:py                # expect exit 0
KAIROS_NO_KEYCHAIN=1 $PY -m pytest -q scripts   # expect 6 failed (reportlab, see conventions), 224 passed
```

- [ ] **Step 12: Screenshot and compare**

Run: `env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/ui-b1/capture.js .local/ui-b1/shots/task1 electron/ui/styles`
Expected: `done 22`. Open each `task1/*.png` next to `before/*.png` and confirm:
- no view lost its styling (the failure mode is a toolbar or table falling back to browser defaults, which means a brace or a moved block went wrong);
- panels are flat with hairline borders, no glow or glass; tabs are underlined, with spacing, on all tabbed views (Overview, FX, Markets, Trading, Risk & models);
- tables have 28px rows and uppercase 10px headers; figures are JetBrains Mono;
- light theme: same structure, white panels on `#F5F7FA`.

Known and left for phase 2: mono font on a few prose lines (Calendar status, Indicators chart caption), outlined driver tags on XAU/USD, tall Workspace fields, the boxed Calendar and Technical toolbars, "Recently retrieved" tags.

- [ ] **Step 13: Commit**

```bash
git add electron/ui/styles electron/ui/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2 electron/ui/vendor/fonts/JetBrainsMono-LICENSE.txt
git commit -m "UI B1 phase 1a: dense tokens (both themes), bundled JetBrains Mono, shared components; four override layers folded away (15 partials to 12, !important 12 to 2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

`git add electron/ui/styles` stages the deletions and the new partials; check `git status --short` shows nothing else staged.

---

### Task 2: Shell markup

**Files:**
- Modify: `electron/ui/template.html` (top-bar Refresh label, six page Refresh buttons, footer)
- Test: `.local/ui-b1/check_phase1.py . shell`

- [ ] **Step 1: Confirm the shell checks fail**

Run: `$PY .local/ui-b1/check_phase1.py . shell`
Expected: exit 1 with

```
FAIL (8):
  - top-bar Refresh is not labelled "Refresh data"
  - page footer still present
  - #mk-refresh is not an icon button with an aria-label
  - #tr-refresh is not an icon button with an aria-label
  - #fx-refresh is not an icon button with an aria-label
  - #pro-refresh is not an icon button with an aria-label
  - #refresh-analytics is not an icon button with an aria-label
  - #refresh-workspace is not an icon button with an aria-label
```

- [ ] **Step 2: Write the template script**

Create `.local/ui-b1/shell_template.py`. Button IDs stay (TypeScript binds by ID, and error states use them as retry targets); only class, tooltip, accessible name and content change. The icon is the same inline SVG as the top-bar Refresh, so it renders offline:

```python
"""Shell markup for the dense B1 redesign (electron/ui/template.html):
  * the top-bar Refresh says what it refreshes ("Refresh data");
  * the six page-header Refresh buttons become 26px icon buttons with a tooltip (IDs unchanged);
  * the page footer is removed.
usage: python3 shell_template.py <repo root>
"""
import pathlib
import sys

path = pathlib.Path(sys.argv[1]) / 'electron' / 'ui' / 'template.html'
html = path.read_text()

ICON = ('<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">'
        '<path d="M20 7v5h-5M4 17v-5h5M5.2 8a7 7 0 0 1 11.5-3L20 8M4 16l3.3 3A7 7 0 0 0 18.8 16"/></svg>')


def sub(old, new):
    global html
    assert html.count(old) == 1, (old[:80], html.count(old))
    html = html.replace(old, new)


def icon_button(old, ident, label, typed=True):
    kind = ' type="button"' if typed else ''
    sub(old, f'<button{kind} class="btn-icon" id="{ident}" title="{label}" aria-label="{label}">{ICON}</button>')


sub('        <span>Refresh</span>\n', '        <span>Refresh data</span>\n')
icon_button('<button type="button" class="btn-secondary" id="mk-refresh">Refresh</button>', 'mk-refresh', 'Refresh markets &amp; news')
icon_button('<button type="button" class="btn-secondary" id="tr-refresh">Refresh</button>', 'tr-refresh', 'Refresh trading desk')
icon_button('<button type="button" class="btn-secondary" id="fx-refresh">Refresh FX data</button>', 'fx-refresh', 'Refresh FX data')
icon_button('<button type="button" class="btn-secondary" id="pro-refresh">Refresh</button>', 'pro-refresh', 'Refresh risk &amp; models')
icon_button('<button id="refresh-analytics" class="btn-secondary">Refresh outcomes</button>', 'refresh-analytics', 'Refresh outcomes', typed=False)
icon_button('<button id="refresh-workspace" class="btn-secondary">Refresh workspace</button>', 'refresh-workspace', 'Refresh workspace', typed=False)

start = html.index('    <!-- Footer -->\n')
end = html.index('    </footer>\n', start) + len('    </footer>\n')
assert 'Economic data · Relative value · Event research' in html[start:end]
html = html[:start] + html[end:]

path.write_text(html)
print('template.html updated')
```

- [ ] **Step 3: Run it**

Run: `$PY .local/ui-b1/shell_template.py .`
Expected: `template.html updated`

- [ ] **Step 4: Run all checks**

Run: `$PY .local/ui-b1/check_phase1.py . all`
Expected: `PASS: phase 1 all checks`

- [ ] **Step 5: Run the gates**

```bash
npm run test:renderer          # expect exit 0
npm run lint                   # expect exit 0
```

- [ ] **Step 6: Rebuild the page and screenshot it**

The capture script swaps CSS only, so rebuild `index.html` to see the markup change, then restart the server so it serves the new page:

```bash
npm run build:scripts && npm run build:electron && npm run build:renderer && $PY scripts/build_dashboard.py   # expect "Built 17 indicators"
```

Restart `$PY scripts/serve_dashboard.py`, then run the capture into `.local/ui-b1/shots/task2`. Confirm: the top bar reads "Refresh data"; Markets, Trading, FX, Accuracy, Risk & models and Workspace show a bordered 26px refresh icon at the right of the page header (hover shows the tooltip); no page ends in the "KAIROS · Macro Terminal" footer. Click one page refresh icon in the running app and confirm the view reloads.

- [ ] **Step 7: Commit**

```bash
git add electron/ui/template.html
git commit -m "UI B1 phase 1b: shell markup: top-bar \"Refresh data\", page Refresh buttons as header icon buttons (IDs unchanged), page footer removed

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Hand-off

- [ ] **Step 1: Show the user the before/after screenshots** (`.local/ui-b1/shots/before`, `task2`), both themes, and list the phase-2 leftovers from Task 1 Step 12.
- [ ] **Step 2: Push only if the user asks.** CI (`.github/workflows/ci.yml`) runs the same gates; pushing `main` would also trigger the Windows release, so this branch is merged only when the user decides.
- [ ] **Step 3: Write the phase 2 plan** (spec section 4, one task per view, Overview first) against this result.
