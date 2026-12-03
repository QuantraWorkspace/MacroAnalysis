# Macro Terminal terminal UI: dense B1 redesign

Date: 2026-11-04 · Status: design approved in conversation (direction, tokens, components, per-view plan), awaiting spec review. Follows `2026-10-17-ui-consistency-design.md`, which is merged; this redesign keeps its rules except where section 6 says otherwise.

## Goal

Make the app read as a clean, dense trading tool ("B1: dense, still Macro Terminal"): flat surfaces, hairline borders, table-first layouts, monospaced numbers, Macro Terminal blue accent. Trim repeated chrome. Every number, table and feature stays, and both themes stay.

Chosen in conversation over two alternatives: A "calm" (same layout, less noise) and C "airy" (fewer things per screen), and over B2 "classic terminal" (black and amber, monospace and uppercase everywhere).

## Evidence (screenshots of all 11 views, dark theme, 2026-11-03)

- Boxes nested in boxes: Calendar toolbar (panel > toolbar box > search box), Indicators search, Technical toolbar.
- Type mixed without a rule: monospace appears in prose-like spots ("Updated Nov 3, 2026" on Indicators, "Hover or tap to inspect history", calendar status lines); sans elsewhere for the same kind of text.
- Pills everywhere: the FX inputs column is a wall of outlined chips; every indicator row has a status chip, most saying "Recently retrieved".
- Glow and gradient decoration: background glow, glass cards, gradient page titles, glowing active nav item, hero glow on the gold call card.
- Overview tiles truncate their labels ("CORE CONSUMER P…", "MONTHLY PAYROLL …").
- Yellow notice lines and long source/meta lines on most pages; a footer repeated on every page.
- Sidebar shows shortcut numbers (1, 2, 3, 8, 9, 0, 4, 5, 6, –, 7) that read as noise.
- CSS: 15 partials, of which `70-readability-v2`, `80-components`, `90-v17-design` and `95-v18-identity` are successive override layers on top of the others; 12 `!important`s; about 30 badge/pill/chip/tag classes and 27 card/tile classes.

## Scope

**In:** design tokens (both themes), bundled JetBrains Mono, shared components, consolidation of the CSS partials, shell restyle, markup changes per view listed in section 4, and the verify-script assertions those markup changes touch.

**Out:** Python backend and data, IPC and `electron/main`, features and their behaviour, moving features between views, copy (apart from labels named here), new runtime dependencies. Element IDs stay the same (code and tests look them up by ID).

## Approach

Two phases on branch `ui/dense-b1`, one commit per step, each passing the gates in section 7.

- **Phase 1 (3 commits): tokens + fonts, components + layer fold, shell.** No TypeScript changes. Every view gets most of the B1 look from this alone.
- **Phase 2 (11 commits): one view per commit**, in the order of section 4.

## 1. Tokens (`styles/00-tokens.css`)

Values, both themes. Existing token names are kept where they exist so current rules keep resolving; new names are added only where noted.

| Role | Dark | Light |
|---|---|---|
| `--bg` | `#04060C` | `#F5F7FA` |
| `--bg-surface` (top bar, sidebar, table header band) | `#070A13` | `#FFFFFF` (header band `#F0F3F7`) |
| `--bg-card` (panel) | `#0A0E1A` | `#FFFFFF` |
| `--bg-card-hover` / row hover | `#0E1528` | `#EEF3FC` |
| `--border` (hairline) | `#161D2E` | `#DDE3EC` |
| `--border-subtle` (row separators) | `#111726` | `#E9EDF3` |
| `--border-hover` (control borders) | `#232D45` | `#C5CFDD` |
| `--text-main` / `-secondary` / `-muted` | `#DCE3F0` / `#A9B5CA` / `#7D8BA6` | `#141C2B` / `#3A4A62` / `#5A6880` |
| `--text-faint` (new: column headers, hints) | `#5E6B85` | `#8592A8` |
| accent text / fill | `#4D9BFF` / `#2F6BFF` | `#0B4FE0` / `#0B4FE0` |
| bullish / bearish / warn (`--neutral`) | `#2FD4A7` / `#FF7B72` / `#E8B84A` | `#0B7F66` / `#C2402F` / `#8A5A00` |

Type: Inter for all words; JetBrains Mono for numbers in tables, stat strips and clocks (`--font-num`). Sentence case; uppercase only for 10px column headers.

| Token | Now | B1 |
|---|---|---|
| `--fs-h1` (page title) | 30 | 18 |
| `--fs-title` (panel title) | 18 | 15 |
| `--fs-kpi` | 26 | 16 |
| `--fs-hero` (gold call) | 64 | 28 |
| `--fs-body` (tables, UI text) | 13 | 12 |
| `--fs-prose` (new: briefs, research, model cards) | | 13, line-height 1.55 |
| `--row-h` | 40 | 28 |
| `--cell-pad-y` / `--cell-pad-x` | 8 / 12 | 4 / 8 |
| `--card-pad` / `--card-gap` / `--section-gap` | 16 / 16 / 24 | 12 / 12 / 16 |
| `--radius-card` / `--radius-control` / `--radius-tag` | 14 / 8 / full | 6 / 4 / 3 |
| `--sidebar-w` | 248 | 184 (icon collapse kept) |
| top bar height | 44 | 36 |

Shadows: none on panels, cards or controls; `--shadow-pop` only on menus, popovers and modals. `--app-glow`, `--glass-*`, `--glow-accent` and `--hero-*` are removed, and every rule that reads them is deleted in the layer fold. `--brand-gradient` stays and is used only by the logo.

Fonts: `vendor/fonts/jetbrains-mono-latin-wght-normal.woff2` (variable weight, OFL) plus its licence file, declared next to Inter. So the Windows build renders the same as macOS rather than falling back to Consolas.

## 2. Shared components (`styles/30-components.css`)

1. **Page header:** title (`--fs-h1`, 650) + one muted meta line (`updated 23:31 · source`), right side holds an (i) source popover and the page's own Refresh as a 26px icon button (see section 6). Long source and provenance lines move into the popover.
2. **Tabs:** underline tabs (2px accent underline on active, muted others, hairline below), no container box. Applies to every `.view-tabs`.
3. **Toolbar:** one wrapping row of 26px controls (segmented control, select, search input, checkboxes), no surrounding box and no box around single controls.
4. **Buttons:** `primary` (filled accent), `secondary` (hairline border), `ghost` (text), `link`. 26px tall, `--radius-control`.
5. **Tag:** one look with tones `up`, `down`, `warn`, `accent`, `neutral`: tinted background, coloured text, no border, `--radius-tag`, 11px. Impact level is a coloured dot plus word.
6. **Stat strip:** key figures in one bordered row of equal cells separated by hairlines; label 10px muted, value in `--font-num`. Replaces KPI cards, home tiles and stat grids.
7. **Panel:** `--bg-card`, 1px `--border`, `--radius-card`, 32px header (title 13/600 left, 10px uppercase meta right), no hover change.
8. **Data table:** 28px rows, 10px uppercase headers on the surface band, `--border-subtle` row separators, hover row, numeric columns in `--font-num` and right-aligned (the existing `components/table-align.ts` already marks numeric columns).
9. **Notice:** one line, warn colour, small icon; at most one per panel. Replaces multi-line yellow paragraphs.

Phase 1 changes no TypeScript: existing class names (`.impact-badge`, `.status-badge`, `.kpi-pill`, `.fx-chip`, `.home-tile`, `.stat-grid`, …) are listed as selectors on the shared rules. Phase 2 renames classes in markup only where a view is rewritten anyway.

## 3. CSS partials (15 → 11)

| File | Content |
|---|---|
| `00-tokens` | Section 1, both themes |
| `10-base` (from `10-base-brand`) | reset, `@font-face` (Inter, JetBrains Mono), body, links, focus ring |
| `20-shell` (from `20-shell-layout`) | top bar, sidebar, page header, main padding |
| `30-components` (from `30-panels`) | section 2 components |
| `40-overview`, `41-fx-matrix`, `42-indicators`, `43-calendar-analysis` | only layout specific to that view; rules that restyle what a component already does are deleted |
| `50-toasts-alerts`, `60-workspace-controls`, `61-badges-scorecard` | kept, retokenised; badge rules fold into the tag component where they duplicate it |
| deleted | `70-readability-v2`, `80-components`, `90-v17-design`, `95-v18-identity`: rules still needed move into 10/20/30, overrides go, their 12 `!important`s go |

`scripts/build_renderer.ts` reads every `.css` file in `styles/` and joins them in name order, so renaming and deleting partials needs no build change.

## 4. Per view (phase 2, in this order)

| # | View | Changes |
|---|---|---|
| 1 | Overview | Gold call card + 11 tiles become a stat strip (Gold call, Regime, USD bias, Next event, Data health, Biggest mover) and an indicator table (Indicator, Last, Chg, Period, Pctl, sparkline). The four summary cards (USD bias, Regime, FX posture, Rates) become a compact playbook table. The yellow data meta line moves into the page header. |
| 2 | Indicators | Category tabs, search and count on one toolbar row. Row status tags only for problems ("Manual update overdue"); "Recently retrieved" is dropped. Detail panel keeps its chart with a tighter header. |
| 3 | Calendar | One toolbar row, no nested boxes. Date/time column on one line with status as faint text. "Why Wrong?" and "Predict" become ghost buttons. Source line into the (i) popover. |
| 4 | FX & central banks | Outlined input chips become compact inline text (`GDP 2.14% · CPI 3.92% · …`); only aging or stale inputs are coloured; source names move to a tooltip. |
| 5 | Markets & news | Brief text uses `--fs-prose`. Tabs and panels per section 2. |
| 6 | Trading desk | Model notice to one line. The gold bias line becomes a stat strip. Entry, Stop and Target become separate numeric columns. |
| 7 | XAU/USD value | Currency-rank chips become a stat strip; rate scenario becomes a toolbar row; hero price 28px; driver verdicts use toned tags. |
| 8 | Technical | Timeframe and actions on a toolbar row; chart panel gets the freed height; source line into the (i) popover. |
| 9 | Accuracy | Four summary cards become a stat strip; tables dense. |
| 10 | Risk & models | Fresh / Aging / Stale cards become a stat strip; dense tables; toned tags. |
| 11 | Workspace | 26px form controls, tighter checkbox grid, "Show details" and "Save preferences" aligned on one row. |

All views: the page footer ("Macro Terminal … Event research") is removed.

## 5. Shell

Top bar 36px: breadcrumb, clocks (`--font-num`), command palette, global Refresh, alerts, theme, help. Sidebar 184px: no shortcut numbers (keyboard shortcuts keep working and stay listed in the help overlay and command palette), active item marked by a 2px accent bar and `--bg-card-hover`, no glow. The sidebar status card keeps its content in a smaller, flatter box.

## 6. Refresh buttons (corrects the conversation)

During design the page-level Refresh buttons were described as duplicates of the global one. They are not: `mk-refresh`, `tr-refresh`, `pro-refresh`, `fx-refresh`, `refresh-calendar`, `refresh-analytics` and `refresh-workspace` each reload their own view's data, and several error states use them as the retry target (`errorState(…, '#mk-refresh')`). As in the 2026-10-17 spec, they all stay, with their IDs. They become 26px secondary icon buttons with a text tooltip in the page header. The global top-bar button keeps its behaviour (FRED download) and its label becomes "Refresh data".

## 7. Verification

- Before any change: screenshots of all 11 views in both themes (offscreen Electron capture against `serve_dashboard.py`, the method used for the evidence above). After every commit: the same set, compared with the previous one.
- Each commit passes `npm run test:renderer`, `npm run lint`, `npm run lint:py`, `python -m pytest -q scripts`, and CI on push. Where a phase 2 commit changes generated markup on purpose, only the assertions that test that markup are updated, and the commit message names them.
- Keyboard: view shortcuts, Cmd-K and tab focus order still work; focus ring visible in both themes.
- End: a Windows installer is built with `npm run package:win` so the bundled fonts can be checked on Windows.

## Risks

- **Specificity after the fold.** Rules in the deleted layers win today by order and `!important`; after the fold, some per-view rules may win instead. Screenshot comparison after the phase 1 layer-fold commit is the check; it is the largest commit and is reviewed on its own.
- **Light theme drift.** Each commit's screenshots include light; any token used only in dark is caught there.
- **Density and readability.** 12px tables are smaller than today. Prose keeps 13px. If a view reads too tight in screenshots, its row height is the first thing to raise, by token, not per rule.

## Working-tree note

`electron/runtime.ts` and `scripts/package_windows.sh` carry uncommitted changes for the private Windows build (bundled `.env` seed). They are unrelated to this redesign and are not part of its commits.
