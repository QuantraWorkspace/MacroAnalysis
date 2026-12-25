# COMEX Gold Futures Desk Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a COMEX gold futures block to the XAU/USD desk with delayed last, settlement, volume, open interest, roll status, and the active month curve, without changing the hero price rule or the monthly long/cash call.

**Architecture:** A new Python feed `cme_gold.py` downloads CME delayed quotes and daily settlements for product 437, joins them by contract month, and caches the combined payload. The gold desk loads that feed beside the existing four desk feeds and renders a new block after macro direction. Missing CME fields stay labelled unavailable. The current hero still uses the live chart, then the fresher of XAUS or Yahoo GC=F.

**Tech Stack:** Python 3 feed scripts, CME public CmeWS JSON, existing `feed_cache` / `feeds.json` whitelist, TypeScript desk renderer, pytest, Node/esbuild harness.

**Spec:** `docs/superpowers/specs/2026-12-24-comex-gold-futures-desk-design.md`

---

## Read this first

- Run every command from `/Users/bunkheangheng/Desktop/Project/FinHubKh/Finhub_Journal/finhubkh_macro_terminal`.
- Use `PYTHONPATH=scripts:py` for pytest so `import cme_gold` resolves through the scripts shim.
- `python3 scripts/test_renderer_gold_desk.py` exits 0 without running tests. Use `python3 -m pytest`.
- Do not commit unless the user asks. Skip every Commit step until then.
- Never print `.env` secrets. Never invent last, settle, volume, or open interest.
- Follow TDD: write the failing test, watch it fail, then write the code.
- Browser-verify the gold desk after the UI lands. Dashboard is `python3 scripts/serve_dashboard.py` at `http://127.0.0.1:8765`.

## File map

- Create: `py/macro_terminal/sources/cme_gold.py` — parse, join, liquid/roll, fetch, cache
- Create: `scripts/cme_gold.py` — compatibility shim, same pattern as `scripts/gold_series.py`
- Create: `scripts/test_cme_gold.py` — frozen quote/settlement tests, no network
- Modify: `scripts/feeds.json` — whitelist `cme-gold`
- Modify: `py/macro_terminal/core/config.py` — `CME_GOLD_TTL_H = 0.25`
- Modify: `web/features/gold/desk.ts` — COMEX block HTML
- Modify: `web/features/gold/relative-value.ts` — load `cme-gold`
- Modify: `scripts/test_renderer_gold_desk.py` — desk HTML assertions
- Modify: `web/styles/60-workspace-controls.css` — curve table spacing if needed
- Modify: `web/README.md` and `web/features/README.md` — mention the COMEX block

Payload shape returned by `cme_gold.build()`:

```python
{
  'available': True,
  'stale': False,
  'quotesAvailable': True,
  'settlementsAvailable': True,
  'quoteDelay': '10 minutes',
  'quoteTradeDate': '24 Dec 2026',
  'settlementTradeDate': '12/22/2026',
  'liquid': {
    'code': 'GCG7', 'month': 'FEB 2027', 'monthKey': '2027-02',
    'last': 3669.6, 'priorSettle': 3618.6, 'settle': 3607.3,
    'volume': 106151, 'openInterest': 266867, 'lastTradeDate': '2027-02-24',
  },
  'nearest': {'code': 'GCZ6', 'month': 'DEC 2026', 'monthKey': '2026-12'},
  'roll': True,
  'curve': [ ... active months ... ],
  'reason': None,
  'note': 'COMEX gold futures. Delayed quotes or daily settlements. Contract rolls are not spot XAU/USD moves.',
}
```

---

### Task 1: Parse frozen CME quotes and settlements

**Files:**
- Create: `scripts/test_cme_gold.py`
- Create: `py/macro_terminal/sources/cme_gold.py`
- Create: `scripts/cme_gold.py`

- [ ] **Step 1: Write the failing parser tests**

Create `scripts/test_cme_gold.py`:

```python
"""COMEX gold quotes and settlements from frozen CME payloads. No network."""
import cme_gold

QUOTES = {
    'quoteDelayed': True,
    'quoteDelay': '10 minutes',
    'tradeDate': '24 Dec 2026',
    'quotes': [
        {'quoteCode': 'GCZ6', 'expirationMonth': 'DEC 2026', 'last': '3655.9', 'priorSettle': '3602.6',
         'volume': '12', 'lastTradeDate': '2026-12-29T06:00:00Z', 'isFrontMonth': False, 'updated': '2026-12-24T06:52:25.146Z'},
        {'quoteCode': 'GCF7', 'expirationMonth': 'JAN 2027', 'last': '3656.1', 'priorSettle': '3605.6',
         'volume': '222', 'lastTradeDate': '2027-01-27T06:00:00Z', 'isFrontMonth': False},
        {'quoteCode': 'GCG7', 'expirationMonth': 'FEB 2027', 'last': '3669.6', 'priorSettle': '3618.6',
         'volume': '23278', 'lastTradeDate': '2027-02-24T06:00:00Z', 'isFrontMonth': True},
        {'quoteCode': 'GCK7', 'expirationMonth': 'MAY 2027', 'last': '-', 'priorSettle': '3664.5',
         'volume': '0', 'lastTradeDate': '2027-05-26T05:00:00Z', 'isFrontMonth': False},
    ],
}

SETTLEMENTS = {
    'tradeDate': '12/22/2026',
    'empty': False,
    'settlements': [
        {'month': 'DEC 26', 'settle': '3589.1', 'volume': '31', 'openInterest': '91', 'change': '-28.2'},
        {'month': 'JAN 27', 'settle': '3594.6', 'volume': '393', 'openInterest': '2,252', 'change': '-28.5'},
        {'month': 'FEB 27', 'settle': '3607.3', 'volume': '106,151', 'openInterest': '266,867', 'change': '-28.6'},
        {'month': 'MAY 27', 'settle': '3664.5', 'volume': '0', 'openInterest': '120', 'change': 'UNCH'},
        {'month': 'Total', 'settle': '', 'volume': '106,575', 'openInterest': '269,330'},
    ],
}


def test_parse_quotes_keeps_dash_last_unavailable():
    rows = cme_gold.parse_quotes(QUOTES)
    by = {r['code']: r for r in rows}
    assert by['GCG7']['monthKey'] == '2027-02'
    assert by['GCG7']['last'] == 3669.6
    assert by['GCG7']['volume'] == 23278
    assert by['GCG7']['frontMonth'] is True
    assert by['GCK7']['last'] is None
    assert by['GCK7']['volume'] == 0


def test_parse_settlements_reads_commas_and_skips_total():
    rows = cme_gold.parse_settlements(SETTLEMENTS)
    by = {r['monthKey']: r for r in rows}
    assert 'Total' not in {r['month'] for r in rows}
    assert by['2027-02']['settle'] == 3607.3
    assert by['2027-02']['volume'] == 106151
    assert by['2027-02']['openInterest'] == 266867
    assert by['2027-01']['openInterest'] == 2252
```

- [ ] **Step 2: Run the parser tests and confirm they fail**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py`

Expected: FAIL with `ModuleNotFoundError: No module named 'cme_gold'` or `AttributeError`.

- [ ] **Step 3: Write the shim and parser**

Create `scripts/cme_gold.py`:

```python
"""Compatibility shim: the module now lives in py/macro_terminal/sources/cme_gold.py.
`import cme_gold` returns that same module object, so attribute patches in tests and callers still apply;
running this file runs the module as __main__."""
import sys
from pathlib import Path

_PY = str(Path(__file__).resolve().parents[1] / 'py')
if _PY not in sys.path:
    sys.path.insert(0, _PY)

if __name__ == '__main__':
    import runpy
    runpy.run_module('macro_terminal.sources.cme_gold', run_name='__main__')
else:
    import macro_terminal.sources.cme_gold as _module
    sys.modules[__name__] = _module
```

Create `py/macro_terminal/sources/cme_gold.py` with at least:

```python
"""COMEX gold futures for the XAU/USD desk: CME delayed quotes and daily settlements."""
from datetime import date, datetime, timedelta, timezone
import json
import sys

from config import CACHE_DIR, CME_GOLD_TTL_H
from http_util import http_get

PRODUCT_ID = 437
QUOTES_URL = f'https://www.cmegroup.com/CmeWS/mvc/quotes/v2/{PRODUCT_ID}'
SETTLEMENTS_URL = 'https://www.cmegroup.com/CmeWS/mvc/Settlements/Futures/Settlements/437/FUT?tradeDate={}'
SNAPSHOT = CACHE_DIR / 'cme-gold.json'
MONTHS = {name: i for i, name in enumerate('JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split(), 1)}
NOTE = 'COMEX gold futures. Delayed quotes or daily settlements. Contract rolls are not spot XAU/USD moves.'


def parse_number(value):
    if value is None:
        return None
    text = str(value).strip().replace(',', '')
    if text in ('', '-', 'UNCH'):
        return None
    if text[-1:] in 'ABab':
        text = text[:-1]
    try:
        return float(text)
    except ValueError:
        return None


def month_key_from_quote(label):
    parts = str(label or '').strip().upper().split()
    if len(parts) != 2 or parts[0][:3] not in MONTHS:
        return None
    return f'{int(parts[1]):04d}-{MONTHS[parts[0][:3]]:02d}'


def month_key_from_settle(label):
    parts = str(label or '').strip().upper().split()
    if len(parts) != 2 or parts[0][:3] not in MONTHS:
        return None
    year = int(parts[1])
    if year < 100:
        year += 2000
    return f'{year:04d}-{MONTHS[parts[0][:3]]:02d}'


def parse_quotes(payload):
    rows = []
    for row in (payload or {}).get('quotes') or []:
        key = month_key_from_quote(row.get('expirationMonth'))
        code = str(row.get('quoteCode') or '').strip()
        if not key or not code:
            continue
        last_trade = str(row.get('lastTradeDate') or '')[:10] or None
        rows.append(dict(
            code=code, month=str(row.get('expirationMonth') or '').strip(), monthKey=key,
            last=parse_number(row.get('last')), priorSettle=parse_number(row.get('priorSettle')),
            volume=parse_number(row.get('volume')), lastTradeDate=last_trade,
            frontMonth=bool(row.get('isFrontMonth')), updated=row.get('updated'),
        ))
    return rows


def parse_settlements(payload):
    rows = []
    for row in (payload or {}).get('settlements') or []:
        month = str(row.get('month') or '').strip()
        if month.lower() == 'total':
            continue
        key = month_key_from_settle(month)
        if not key:
            continue
        rows.append(dict(
            month=month, monthKey=key, settle=parse_number(row.get('settle')),
            volume=parse_number(row.get('volume')), openInterest=parse_number(row.get('openInterest')),
            change=parse_number(row.get('change')),
        ))
    return rows
```

Add `CME_GOLD_TTL_H = 0.25` next to `CROSS_ASSET_TTL_H` in `py/macro_terminal/core/config.py`. The parser module can import it even before fetch exists.

- [ ] **Step 4: Run the parser tests and confirm they pass**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py`

Expected: PASS, 2 tests.

- [ ] **Step 5: Commit**

Skip unless the user asks.

---

### Task 2: Join months, pick the liquid contract, and flag the roll

**Files:**
- Modify: `scripts/test_cme_gold.py`
- Modify: `py/macro_terminal/sources/cme_gold.py`

- [ ] **Step 1: Add failing join / liquid / roll tests**

Append to `scripts/test_cme_gold.py`:

```python
def test_build_picks_highest_open_interest_and_flags_roll():
    out = cme_gold.build(QUOTES, SETTLEMENTS)
    assert out['available'] is True
    assert out['liquid']['code'] == 'GCG7'
    assert out['liquid']['openInterest'] == 266867
    assert out['liquid']['last'] == 3669.6
    assert out['liquid']['settle'] == 3607.3
    assert out['nearest']['code'] == 'GCG7' or out['nearest']['monthKey'] == '2027-02'
    # Fixture marks GCG7 as front month, so roll is false here.
    assert out['roll'] is False
    months = [r['monthKey'] for r in out['curve']]
    assert '2027-02' in months
    assert '2027-05' in months  # open interest keeps May on the curve even with last '-'
    assert all(r['last'] is not None or r['volume'] is not None or r['openInterest'] is not None for r in out['curve'])


def test_build_flags_roll_when_nearest_month_is_not_liquid():
    quotes = {
        **QUOTES,
        'quotes': [
            {**QUOTES['quotes'][0], 'isFrontMonth': True},
            QUOTES['quotes'][1],
            {**QUOTES['quotes'][2], 'isFrontMonth': False},
            QUOTES['quotes'][3],
        ],
    }
    out = cme_gold.build(quotes, SETTLEMENTS)
    assert out['nearest']['code'] == 'GCZ6'
    assert out['liquid']['code'] == 'GCG7'
    assert out['roll'] is True


def test_build_falls_back_to_quote_volume_when_settlements_missing():
    out = cme_gold.build(QUOTES, None)
    assert out['settlementsAvailable'] is False
    assert out['liquid']['code'] == 'GCG7'
    assert out['liquid']['openInterest'] is None
    assert out['liquid']['last'] == 3669.6


def test_build_keeps_settlements_when_quotes_missing():
    out = cme_gold.build(None, SETTLEMENTS)
    assert out['quotesAvailable'] is False
    assert out['liquid']['monthKey'] == '2027-02'
    assert out['liquid']['last'] is None
    assert out['liquid']['settle'] == 3607.3
    assert out['liquid']['openInterest'] == 266867


def test_build_unavailable_when_both_missing():
    out = cme_gold.build(None, None)
    assert out['available'] is False
    assert 'unavailable' in (out['reason'] or '').lower()
```

The first test currently expects `nearest` from `isFrontMonth`. In `QUOTES`, `GCG7` is marked front month, matching CME's delayed board on 24 Dec 2026 where December is not front. Keep that fixture.

- [ ] **Step 2: Run the new tests and confirm they fail**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py`

Expected: FAIL because `build` is missing.

- [ ] **Step 3: Implement join, liquid month, nearest month, roll, and curve**

Add to `py/macro_terminal/sources/cme_gold.py`:

```python
def _by_month(rows):
    return {r['monthKey']: r for r in rows}


def nearest_month(quotes, settlements, today=None):
    today = today or date.today().isoformat()
    flagged = next((q for q in quotes if q.get('frontMonth')), None)
    if flagged:
        return flagged
    upcoming = [q for q in quotes if q.get('lastTradeDate') and q['lastTradeDate'] >= today]
    if upcoming:
        return upcoming[0]
    if quotes:
        return quotes[0]
    if settlements:
        first = settlements[0]
        return dict(code=None, month=first['month'], monthKey=first['monthKey'])
    return None


def liquid_month(joined, settlements_available):
    if settlements_available:
        ranked = [r for r in joined if r.get('openInterest') is not None]
        if ranked:
            return max(ranked, key=lambda r: r['openInterest'])
    ranked = [r for r in joined if r.get('volume') is not None]
    return max(ranked, key=lambda r: r['volume']) if ranked else (joined[0] if joined else None)


def active_curve(joined):
    return [r for r in joined if r.get('last') is not None or r.get('volume') is not None or r.get('openInterest') is not None]


def join_months(quotes, settlements):
    qmap, smap = _by_month(quotes), _by_month(settlements)
    keys = list(dict.fromkeys([*(q['monthKey'] for q in quotes), *(s['monthKey'] for s in settlements)]))
    out = []
    for key in keys:
        q, s = qmap.get(key) or {}, smap.get(key) or {}
        out.append(dict(
            code=q.get('code'), month=q.get('month') or s.get('month'), monthKey=key,
            last=q.get('last'), priorSettle=q.get('priorSettle'),
            settle=s.get('settle'),
            volume=s.get('volume') if s.get('volume') is not None else q.get('volume'),
            openInterest=s.get('openInterest'),
            lastTradeDate=q.get('lastTradeDate'),
            frontMonth=bool(q.get('frontMonth')),
        ))
    return out


def build(quotes_payload, settlements_payload, stale=False, reason=None, today=None):
    quotes = parse_quotes(quotes_payload) if quotes_payload else []
    settlements = parse_settlements(settlements_payload) if settlements_payload else []
    quotes_ok = bool(quotes)
    settles_ok = bool(settlements)
    if not quotes_ok and not settles_ok:
        return dict(available=False, stale=stale, quotesAvailable=False, settlementsAvailable=False,
                    liquid=None, nearest=None, roll=False, curve=[], reason=reason or 'COMEX gold futures unavailable.',
                    note=NOTE)
    joined = join_months(quotes, settlements)
    nearest = nearest_month(quotes, settlements, today=today)
    liquid = liquid_month(joined, settles_ok)
    nearest_key = (nearest or {}).get('monthKey')
    liquid_key = (liquid or {}).get('monthKey')
    return dict(
        available=True, stale=stale, quotesAvailable=quotes_ok, settlementsAvailable=settles_ok,
        quoteDelay=(quotes_payload or {}).get('quoteDelay') or '10 minutes',
        quoteTradeDate=(quotes_payload or {}).get('tradeDate'),
        settlementTradeDate=(settlements_payload or {}).get('tradeDate'),
        liquid=liquid, nearest=nearest, roll=bool(nearest_key and liquid_key and nearest_key != liquid_key),
        curve=active_curve(joined), reason=reason, note=NOTE,
    )
```

Volume on the joined row prefers settlement volume when present, matching the official daily print. Quote volume remains the fallback.

- [ ] **Step 4: Run the join tests and confirm they pass**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py`

Expected: PASS.

- [ ] **Step 5: Commit**

Skip unless the user asks.

---

### Task 3: Fetch CME, walk settlements back, and keep a last-good snapshot

**Files:**
- Modify: `scripts/test_cme_gold.py`
- Modify: `py/macro_terminal/sources/cme_gold.py`

- [ ] **Step 1: Add failing fetch tests with a fake getter**

Append:

```python
def test_fetch_walks_back_empty_settlement_dates(monkeypatch, tmp_path):
    calls = []

    def getter(url):
        calls.append(url)
        if url == cme_gold.QUOTES_URL:
            return json.dumps(QUOTES)
        if 'tradeDate=12/24/2026' in url or 'tradeDate=12/23/2026' in url:
            return json.dumps({'tradeDate': url[-10:], 'empty': True, 'settlements': []})
        if 'tradeDate=12/22/2026' in url:
            return json.dumps(SETTLEMENTS)
        raise AssertionError(url)

    monkeypatch.setattr(cme_gold, 'SNAPSHOT', tmp_path / 'cme-gold.json')
    out = cme_gold.fetch_all(today=__import__('datetime').date(2026, 12, 24), get=getter)
    assert out['available'] is True
    assert out['settlementTradeDate'] == '12/22/2026'
    assert out['liquid']['code'] == 'GCG7'
    assert any('quotes/v2/437' in u for u in calls)


def test_fetch_keeps_snapshot_when_live_download_fails(monkeypatch, tmp_path):
    snap = tmp_path / 'cme-gold.json'
    good = cme_gold.build(QUOTES, SETTLEMENTS)
    snap.write_text(json.dumps(good))
    monkeypatch.setattr(cme_gold, 'SNAPSHOT', snap)

    def getter(url):
        raise OSError('blocked')

    out = cme_gold.fetch_all(today=__import__('datetime').date(2026, 12, 24), get=getter)
    assert out['available'] is True
    assert out['stale'] is True
    assert out['liquid']['code'] == 'GCG7'
```

Add `import json` at the top of the test file.

- [ ] **Step 2: Run fetch tests and confirm they fail**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py`

Expected: FAIL because `fetch_all` is missing.

- [ ] **Step 3: Implement fetch, walk-back, snapshot, and CLI**

Add to `cme_gold.py`:

```python
def _read_snapshot():
    try:
        return json.loads(SNAPSHOT.read_text())
    except (OSError, ValueError):
        return None


def _write_snapshot(payload):
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    tmp = SNAPSHOT.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload))
    tmp.replace(SNAPSHOT)


def fetch_settlements(today=None, get=None):
    getter = get or (lambda url: http_get(url, timeout=20, headers={'Accept': 'application/json'}))
    today = today or date.today()
    last_error = 'CME gold settlements unavailable.'
    for offset in range(0, 10):
        day = today - timedelta(days=offset)
        url = SETTLEMENTS_URL.format(day.strftime('%m/%d/%Y'))
        try:
            payload = json.loads(getter(url))
        except Exception as error:  # noqa: BLE001
            last_error = f'CME gold settlements unavailable ({type(error).__name__}).'
            continue
        if parse_settlements(payload):
            return payload
    raise ValueError(last_error)


def fetch_quotes(get=None):
    getter = get or (lambda url: http_get(url, timeout=20, headers={'Accept': 'application/json'}))
    payload = json.loads(getter(QUOTES_URL))
    if not parse_quotes(payload):
        raise ValueError('CME gold quotes unavailable.')
    return payload


def fetch_all(today=None, get=None):
    quotes = settlements = None
    errors = []
    try:
        quotes = fetch_quotes(get=get)
    except Exception as error:  # noqa: BLE001
        errors.append(str(error) if isinstance(error, ValueError) else 'CME gold quotes unavailable.')
    try:
        settlements = fetch_settlements(today=today, get=get)
    except Exception as error:  # noqa: BLE001
        errors.append(str(error) if isinstance(error, ValueError) else 'CME gold settlements unavailable.')
    built = build(quotes, settlements, reason='; '.join(errors) or None, today=today.isoformat() if today else None)
    if built['available']:
        _write_snapshot(built)
        return built
    cached = _read_snapshot()
    if cached and cached.get('available'):
        cached['stale'] = True
        cached['reason'] = built.get('reason') or 'CME gold futures unavailable.'
        return cached
    return built


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    print(json.dumps(cached_or_fetch('cme-gold', fetch_all, CME_GOLD_TTL_H, '--refresh' in sys.argv), allow_nan=False))
```

`fetch_all` must accept `today=` as a date so tests can pin 24 Dec 2026. `nearest_month` already takes an ISO date string.

- [ ] **Step 4: Run fetch tests and confirm they pass**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py`

Expected: PASS.

- [ ] **Step 5: Commit**

Skip unless the user asks.

---

### Task 4: Whitelist the `cme-gold` feed

**Files:**
- Modify: `scripts/feeds.json`
- Modify: `scripts/test_cme_gold.py`

- [ ] **Step 1: Write a failing registry test**

Append:

```python
def test_cme_gold_feed_is_whitelisted():
    import json
    from pathlib import Path
    feeds = json.loads((Path(__file__).parent / 'feeds.json').read_text())
    assert feeds['cme-gold']['script'] == 'cme_gold.py'
    assert '--refresh' in feeds['cme-gold']['flags']
```

- [ ] **Step 2: Run it and confirm it fails**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py::test_cme_gold_feed_is_whitelisted`

Expected: FAIL with `KeyError: 'cme-gold'`.

- [ ] **Step 3: Add the feed**

In `scripts/feeds.json`, after `"gold-drivers"`:

```json
  "cme-gold":     {"script": "cme_gold.py", "flags": ["--refresh"], "timeoutMs": 60000},
```

- [ ] **Step 4: Re-run the registry test**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py`

Expected: PASS.

- [ ] **Step 5: Commit**

Skip unless the user asks.

---

### Task 5: Render the COMEX block on the gold desk

**Files:**
- Modify: `scripts/test_renderer_gold_desk.py`
- Modify: `web/features/gold/desk.ts`

- [ ] **Step 1: Add failing desk HTML tests**

In the harness, add a `cme` fixture and pass it into `goldDeskHtml`. Keep existing calls working when `cme` is omitted: omitted CME must render `COMEX gold futures unavailable` and must not invent `GCG7`.

Add this fixture after `liquidity`:

```javascript
const cme = {
  available: true, stale: false, quotesAvailable: true, settlementsAvailable: true,
  quoteDelay: '10 minutes', quoteTradeDate: '24 Dec 2026', settlementTradeDate: '12/22/2026',
  liquid: { code: 'GCG7', month: 'FEB 2027', last: 3669.6, settle: 3607.3, volume: 106151, openInterest: 266867, lastTradeDate: '2027-02-24' },
  nearest: { code: 'GCZ6', month: 'DEC 2026' },
  roll: true,
  curve: [
    { code: 'GCZ6', month: 'DEC 2026', last: 3655.9, settle: 3589.1, volume: 31, openInterest: 91, lastTradeDate: '2026-12-29' },
    { code: 'GCG7', month: 'FEB 2027', last: 3669.6, settle: 3607.3, volume: 106151, openInterest: 266867, lastTradeDate: '2027-02-24' },
  ],
  note: 'COMEX gold futures. Delayed quotes or daily settlements. Contract rolls are not spot XAU/USD moves.',
};
const cmeHtml = goldDeskHtml({ live, rule, chart: null, cross, drivers, cot, liquidity, cme, pending: {}, notes: {} });
const cmeMissing = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity, cme: null,
  pending: { cme: false }, notes: { cme: 'feed down' },
});
const cmeQuotesOnly = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity,
  cme: { ...cme, settlementsAvailable: false, liquid: { ...cme.liquid, settle: null, openInterest: null }, curve: cme.curve.map(r => ({ ...r, settle: null, openInterest: null })) },
  pending: {}, notes: {},
});
```

Update every existing `goldDeskHtml({...})` call to include `cme` except `missing` and `cmeMissing`, so the current full-page assertions still see a complete desk. Add `cme` to `full` as well:

```javascript
const full = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity, cme,
  pending: {}, notes: {},
});
```

Add these keys to `out`:

```javascript
  fullHasCme: full.includes('COMEX gold futures') && full.includes('GCG7') && full.includes('3,669.60') && full.includes('266,867') && full.includes('Roll'),
  fullCmeKeepsHero: full.includes('3,685.90'),
  fullCmeCurve: full.includes('DEC 2026') && full.includes('FEB 2027') && full.includes('2027-02-24'),
  cmeMissingUnavailable: cmeMissing.includes('COMEX gold futures unavailable') && !cmeMissing.includes('GCG7'),
  cmeQuotesOnlyNoOi: cmeQuotesOnly.includes('3,669.60') && cmeQuotesOnly.includes('Open interest') && cmeQuotesOnly.includes('unavailable'),
  missingCmeInvented: missing.includes('GCG7') || missing.includes('266,867'),
```

Treat `missingCmeInvented` like the other invented-gap keys: it must be false.

In the Python assertion loop:

```python
        if key in ('missingInvented', 'missingDirectionInvented', 'missingCmeInvented'):
            assert value is False, out
```

- [ ] **Step 2: Run the desk test and confirm it fails**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_renderer_gold_desk.py`

Expected: FAIL on `fullHasCme` or `cmeMissingUnavailable`.

- [ ] **Step 3: Render the block in `desk.ts`**

Add helpers and insert the section after `macroDirectionHtml(...)`.

```typescript
function cmeNumber(n: any, digits = 2) {
  return finite(n) ? number(n, digits) : 'unavailable';
}

function cmeHtml(cme: any, pending: boolean, note: string) {
  if (pending && !cme) return pendingOrMissing(true, '', 'COMEX gold futures');
  if (!cme?.available) return pendingOrMissing(false, cme?.reason || note, 'COMEX gold futures');
  const liq = cme.liquid || {};
  const roll = cme.roll ? `Roll · nearest ${cme.nearest?.code || cme.nearest?.month || 'month'} · liquid ${liq.code || liq.month || 'month'}` : 'Front month is liquid';
  const tiles = `<div class="stat-grid gold-desk-stats">
      <div class="fx-hero"><span>Liquid month</span><strong>${escape(liq.code || '—')}</strong><small>${escape(liq.month || '')}</small></div>
      <div class="fx-hero"><span>Delayed last</span><strong>${finite(liq.last) ? number(liq.last, 2) : 'unavailable'}</strong><small>${escape(cme.quoteDelay || '10 minutes')} delayed · ${escape(cme.quoteTradeDate || '')}</small></div>
      <div class="fx-hero"><span>Settlement</span><strong>${finite(liq.settle) ? number(liq.settle, 2) : 'unavailable'}</strong><small>${escape(cme.settlementTradeDate || '')}</small></div>
      <div class="fx-hero"><span>Volume</span><strong>${finite(liq.volume) ? number(liq.volume, 0) : 'unavailable'}</strong><small>contracts</small></div>
      <div class="fx-hero"><span>Open interest</span><strong>${finite(liq.openInterest) ? number(liq.openInterest, 0) : 'unavailable'}</strong><small>prior session on the settlement report</small></div>
      <div class="fx-hero"><span>Roll</span><strong>${escape(cme.roll ? 'Roll' : 'No roll')}</strong><small>${escape(roll)}</small></div>
    </div>`;
  const rows = (cme.curve || []).map((r: any) => `<tr>
      <td><strong>${escape(r.code || r.month || '')}</strong><small>${escape(r.month || '')}</small></td>
      <td class="fx-num">${finite(r.last) ? number(r.last, 2) : 'unavailable'}</td>
      <td class="fx-num">${finite(r.settle) ? number(r.settle, 2) : 'unavailable'}</td>
      <td class="fx-num">${finite(r.volume) ? number(r.volume, 0) : 'unavailable'}</td>
      <td class="fx-num">${finite(r.openInterest) ? number(r.openInterest, 0) : 'unavailable'}</td>
      <td>${escape(r.lastTradeDate || '—')}</td>
    </tr>`).join('');
  const stale = cme.stale ? ' · stale snapshot' : '';
  return `${tiles}
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Month</th><th>Last</th><th>Settle</th><th>Volume</th><th>Open interest</th><th>Last trade</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="mc-meta">${escape(cme.note || '')}${escape(stale)}</p>`;
}
```

In `goldDeskHtml`:

```typescript
    ${macroDirectionHtml(input.liquidity, !!pending.liquidity, notes.liquidity || '')}
    <section class="gold-desk-block">
      <h3 class="gold-desk-title">COMEX gold futures</h3>
      ${cmeHtml(input.cme, !!pending.cme, notes.cme || '')}
    </section>
```

`cmeNumber` can stay unused if the tiles already branch on `finite`. Do not change `pickGoldQuote`.

The quotes-only fixture must show the word `unavailable` next to open interest so `cmeQuotesOnlyNoOi` passes.

- [ ] **Step 4: Run the desk test and confirm it passes**

Run: `PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_renderer_gold_desk.py`

Expected: PASS. Existing hero, CASH, and macro-direction assertions still pass.

- [ ] **Step 5: Commit**

Skip unless the user asks.

---

### Task 6: Load the feed on the gold page and document it

**Files:**
- Modify: `web/features/gold/relative-value.ts`
- Modify: `web/styles/60-workspace-controls.css`
- Modify: `web/README.md`
- Modify: `web/features/README.md`

- [ ] **Step 1: Extend desk state and feed loading**

In `relative-value.ts`, add `cme` to the desk object:

```typescript
const desk: {
  cross: any; drivers: any; cot: any; liquidity: any; cme: any;
  pending: { cross: boolean; drivers: boolean; cot: boolean; liquidity: boolean; cme: boolean };
  notes: Record<string, string>;
  started: boolean;
} = {
  cross: null, drivers: null, cot: null, liquidity: null, cme: null,
  pending: { cross: true, drivers: true, cot: true, liquidity: true, cme: true },
  notes: {}, started: false,
};
```

Pass `cme: desk.cme` into `goldDeskHtml`.

Change `loadDeskFeed` key union to include `'cme'`.

In `loadDeskFeeds`:

```typescript
  void loadDeskFeed('cme', 'cme-gold');
```

- [ ] **Step 2: Keep the existing gold desk CSS**

The block reuses `.gold-desk-block`, `.stat-grid`, `.fx-hero`, and `.fx-table`. Add a rule only if the six tiles wrap poorly:

```css
.gold-desk-block .gold-desk-stats {
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
}
```

Put it in `web/styles/60-workspace-controls.css` under the existing gold desk rules. Do not edit generated `web/style.css`.

- [ ] **Step 3: Update docs**

In `web/README.md`, extend the Relative value paragraph with: the COMEX gold futures block shows the liquid month, delayed last, settlement, volume, open interest, roll status, and the active month curve.

In `web/features/README.md`, change the gold row to mention the COMEX futures block.

- [ ] **Step 4: Typecheck and rebuild**

Run:

```bash
npm run typecheck:renderer
npm run build
```

Expected: both exit 0. `scripts/build_renderer.ts` rebuilds `web/style.css` from the partials.

- [ ] **Step 5: Commit**

Skip unless the user asks.

---

### Task 7: Verify tests, live payload, and the gold desk in the browser

**Files:**
- Test only. No production edits unless verification finds a bug.

- [ ] **Step 1: Run the focused tests**

```bash
PYTHONPATH=scripts:py python3 -m pytest -q scripts/test_cme_gold.py scripts/test_renderer_gold_desk.py scripts/test_renderer_markets.py scripts/test_fed_watch.py
python3 -m ruff check py/macro_terminal/sources/cme_gold.py scripts/test_cme_gold.py scripts/test_renderer_gold_desk.py
```

Expected: all selected tests pass, ruff clean.

- [ ] **Step 2: Refresh the live feed and read the payload**

```bash
PYTHONPATH=scripts:py python3 scripts/cme_gold.py --refresh > /tmp/cme-gold.json
python3 -c "import json; p=json.load(open('/tmp/cme-gold.json')); print(p.get('available'), p.get('liquid'), p.get('roll'), p.get('settlementTradeDate'), p.get('reason'))"
```

Expected: `available True`, a liquid contract code, numeric last or settle from CME, no invented zeros. If CME is down, last-good or unavailable is acceptable; the page must say so.

- [ ] **Step 3: Browser-check the gold desk**

Open `http://127.0.0.1:8765/?v=cmegold1#exogenous`. Confirm:

- Hero price still follows the live chart / XAUS / GC=F rule
- Monthly call still CASH or LONG from v2
- COMEX gold futures block shows liquid month, delayed last, settlement, volume, open interest, roll, and curve
- Fair value and copper/gold dates are unchanged
- If a CME field is missing, the tile says unavailable

- [ ] **Step 4: Commit**

Skip unless the user asks.

---

## Spec coverage

- Gold desk only, no copper/Treasuries/FX: Tasks 5-6
- Quotes + settlements, walk-back, stale snapshot, no invented numbers: Tasks 1-3
- Liquid month by open interest, volume fallback, roll flag: Task 2
- Active curve: Task 2 and Task 5
- Hero unchanged: Task 5 assertions `fullCmeKeepsHero` and Task 7 browser check
- Partial failure: Task 2 quotes-only / settlements-only, Task 5 quotes-only HTML
- Docs: Task 6
- Browser check: Task 7
