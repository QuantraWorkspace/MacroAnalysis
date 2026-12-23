"""Prospective USD, regime and FX outcome ledger.

The first freeze of each calendar month is kept. USD and FX calls are graded
against later FRED market prices. Regime rows record the frozen label, whether
the next month kept that label, and the subsequent broad-dollar move. Playbooks
stay descriptive.
"""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import json
import math
import os

from config import ANALYTICS_DIR, FX_LEVEL_SERIES
from file_lock import lock_exclusive
from gold_bias import calendar_month, rate_stats
from macro_score import compute as usd_compute
from series_registry import BROAD_USD

LEDGER = ANALYTICS_DIR / 'desk_outcomes.json'
USD_HORIZON_DAYS = 28
FX_HORIZON_DAYS = 21
USD_SERIES = BROAD_USD
CROSS_LEGS = {
    'EURJPY': ('DEXUSEU', 'DEXJPUS', 'mul'),
    'GBPJPY': ('DEXUSUK', 'DEXJPUS', 'mul'),
    'AUDJPY': ('DEXUSAL', 'DEXJPUS', 'mul'),
    'EURGBP': ('DEXUSEU', 'DEXUSUK', 'div'),
}


@contextmanager
def ledger():
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.with_suffix('.lock').open('a') as lock:
        lock_exclusive(lock)
        data = json.loads(LEDGER.read_text()) if LEDGER.exists() else {'version': 1, 'usd': {}, 'regime': {}, 'fx': {}}
        data.setdefault('usd', {})
        data.setdefault('regime', {})
        data.setdefault('fx', {})
        yield data
        temp = LEDGER.with_suffix('.tmp')
        temp.write_text(json.dumps(data, allow_nan=False))
        temp.replace(LEDGER)


def _web_mode():
    return os.environ.get('MACRO_WEB_MODE', '').strip().lower() in ('1', 'true', 'yes')


def _finite(value):
    return type(value) in (int, float) and not isinstance(value, bool) and math.isfinite(value)


def price_history(series_id):
    """Daily FRED observations as [(date, value)]. Cache-only in web mode."""
    from feed_cache import cached_or_fetch
    from live_data import fetch_fred

    def fetch():
        payload = fetch_fred(series_id)
        return [[d, v] for d, v in payload['rows']]

    rows = cached_or_fetch(f'desk-px-{series_id}', fetch, 12, allow_blocking_fetch=not _web_mode())
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        try:
            out.append((str(row[0]), float(row[1])))
        except (TypeError, ValueError, IndexError):
            continue
    out.sort()
    return out


def price_on_or_before(rows, day):
    chosen = None
    for d, v in rows:
        if d <= day:
            chosen = (d, v)
        else:
            break
    return chosen


def price_on_or_after(rows, day):
    for d, v in rows:
        if d >= day:
            return d, v
    return None


def pair_level(pair, day, history):
    if pair in FX_LEVEL_SERIES:
        rows = history.get(FX_LEVEL_SERIES[pair]['series']) or []
        hit = price_on_or_before(rows, day)
        return hit[1] if hit else None
    spec = CROSS_LEGS.get(pair)
    if not spec:
        return None
    left = price_on_or_before(history.get(spec[0]) or [], day)
    right = price_on_or_before(history.get(spec[1]) or [], day)
    if not left or not right or right[1] == 0:
        return None
    return left[1] * right[1] if spec[2] == 'mul' else left[1] / right[1]


def _fx_payload():
    from feed_cache import load
    cached = load('fx-scorecards')
    payload = cached.get('payload') if cached else None
    return payload if isinstance(payload, dict) and payload.get('currencies') else None


def pair_rows(usd_score, fx_payload):
    fx_usd = ((fx_payload or {}).get('currencies') or {}).get('USD', {}).get('score')
    scores = {'USD': fx_usd if _finite(fx_usd) else usd_score}
    for ccy, row in (fx_payload or {}).get('currencies', {}).items():
        scores[ccy] = row.get('score')
    pairs = ['EURUSD', 'USDJPY', 'GBPUSD', 'AUDUSD', 'USDCAD', 'USDCHF', 'EURJPY', 'GBPJPY', 'AUDJPY', 'EURGBP']
    out = []
    for pair in pairs:
        base, quote = pair[:3], pair[3:]
        b, q = scores.get(base), scores.get(quote)
        if not _finite(b) or not _finite(q):
            continue
        score = math.floor((b - q) * 10 + 0.5) / 10
        favoured = base if score > 0 else quote if score < 0 else None
        out.append(dict(pair=pair, score=score, favoured=favoured, base=base, quote=quote))
    return out


def freeze_month(data, now=None):
    now = now or datetime.now(timezone.utc)
    month = calendar_month(now.date())
    calc = usd_compute((data or {}).get('series') or [], vintage=False)
    if not calc:
        return None
    fx = _fx_payload()
    with ledger() as store:
        if month not in store['usd']:
            store['usd'][month] = dict(
                month=month, frozenAt=now.isoformat(), cutoff=calc['cutoff'], netScore=calc['netScore'],
                stance=calc['stance'], direction=calc['direction'], vintage=False,
                inputs=calc['inputs'], outcome=None, usdMove=None, hit=None, scoredAt=None,
            )
        if month not in store['regime']:
            store['regime'][month] = dict(
                month=month, frozenAt=now.isoformat(), regimeId=calc['regimeId'], regimeName=calc['regimeName'],
                growthAvg=calc['growthAvg'], inflAvg=calc['inflAvg'], persisted=None, usdMove=None, scoredAt=None,
            )
        if fx:
            for row in pair_rows(calc['netScore'], fx):
                key = f"{month}:{row['pair']}"
                if key in store['fx'] or not row['favoured']:
                    continue
                store['fx'][key] = dict(
                    month=month, pair=row['pair'], frozenAt=now.isoformat(), score=row['score'],
                    favoured=row['favoured'], outcome=None, pairMove=None, hit=None, scoredAt=None,
                )
    return calc


def _score_usd(store, now):
    pending = [row for row in store['usd'].values() if row.get('hit') is None and row.get('direction') != 'neutral']
    if not pending:
        return
    history = price_history(USD_SERIES)
    if not history:
        return
    today = now.date().isoformat()
    for row in pending:
        start_day = row['frozenAt'][:10]
        start = price_on_or_before(history, start_day) or price_on_or_after(history, start_day)
        horizon = (date.fromisoformat(start_day) + timedelta(days=USD_HORIZON_DAYS)).isoformat()
        if horizon > today:
            continue
        end = price_on_or_after(history, horizon) or price_on_or_before(history, today)
        if not start or not end or start[1] == 0 or end[0] <= start[0]:
            continue
        move = (end[1] / start[1] - 1.0) * 100.0
        hit = move > 0 if row['direction'] == 'hawkish' else move < 0
        row.update(outcome=end[0], usdMove=round(move, 3), hit=bool(hit), scoredAt=now.isoformat(),
                   startPrice=start[1], endPrice=end[1], priceSeries=USD_SERIES)


def _score_regime(store, data, now):
    month_now = calendar_month(now.date())
    calc = usd_compute((data or {}).get('series') or [], vintage=False) if data else None
    history = None
    for row in store['regime'].values():
        if row.get('scoredAt') or row['month'] >= month_now:
            continue
        if history is None:
            history = price_history(USD_SERIES)
        start_day = row['frozenAt'][:10]
        horizon = (date.fromisoformat(start_day) + timedelta(days=USD_HORIZON_DAYS)).isoformat()
        move = None
        if history:
            start = price_on_or_before(history, start_day) or price_on_or_after(history, start_day)
            end = price_on_or_after(history, horizon) or price_on_or_before(history, now.date().isoformat())
            if start and end and start[1] and end[0] > start[0] and horizon <= now.date().isoformat():
                move = round((end[1] / start[1] - 1.0) * 100.0, 3)
        persisted = None
        if calc and month_now > row['month']:
            persisted = calc['regimeId'] == row['regimeId']
        if move is None and persisted is None:
            continue
        row.update(usdMove=move, persisted=persisted, scoredAt=now.isoformat() if move is not None or persisted is not None else None)


def _score_fx(store, now):
    pending = [row for row in store['fx'].values() if row.get('hit') is None]
    if not pending:
        return
    needed = set()
    for spec in FX_LEVEL_SERIES.values():
        needed.add(spec['series'])
    for legs in CROSS_LEGS.values():
        needed.update(legs[:2])
    history = {sid: price_history(sid) for sid in needed}
    today = now.date().isoformat()
    for row in pending:
        start_day = row['frozenAt'][:10]
        horizon = (date.fromisoformat(start_day) + timedelta(days=FX_HORIZON_DAYS)).isoformat()
        if horizon > today:
            continue
        start = pair_level(row['pair'], start_day, history)
        end = pair_level(row['pair'], today, history)
        # Prefer the first H.10 print on or after the horizon when one exists.
        later_day = None
        if row['pair'] in FX_LEVEL_SERIES:
            hit = price_on_or_after(history.get(FX_LEVEL_SERIES[row['pair']]['series']) or [], horizon)
            later_day = hit[0] if hit else None
            if hit:
                end = hit[1]
        if start in (None, 0) or end is None:
            continue
        move = (end / start - 1.0) * 100.0
        # Positive pair move means the base currency strengthened versus the quote.
        base_won = move > 0
        favoured_base = row['favoured'] == row['pair'][:3]
        hit = base_won if favoured_base else (move < 0)
        row.update(outcome=later_day or today, pairMove=round(move, 3), hit=bool(hit), scoredAt=now.isoformat())


def _pack(rows, scored_key='hit'):
    scored = [r for r in rows if r.get(scored_key) is not None]
    pending = [r for r in rows if r.get(scored_key) is None]
    hits = sum(1 for r in scored if r.get(scored_key))
    stats = rate_stats(hits, len(scored))
    return dict(scored=len(scored), pending=len(pending), hits=hits, events=sorted(rows, key=lambda r: r.get('frozenAt') or '', reverse=True)[:40], **stats)


def report_from_store(store):
    usd_rows = list(store.get('usd', {}).values())
    regime_rows = list(store.get('regime', {}).values())
    fx_rows = list(store.get('fx', {}).values())
    directional = [r for r in usd_rows if r.get('direction') != 'neutral']
    usd_scored = [r for r in directional if r.get('hit') is not None]
    usd_hits = sum(1 for r in usd_scored if r.get('hit'))
    persisted = [r for r in regime_rows if r.get('persisted') is not None]
    persist_hits = sum(1 for r in persisted if r.get('persisted'))
    persist_stats = rate_stats(persist_hits, len(persisted))
    return dict(
        usdScore=dict(scored=len(usd_scored), pending=sum(1 for r in directional if r.get('hit') is None),
                      hits=usd_hits, events=sorted(usd_rows, key=lambda r: r.get('frozenAt') or '', reverse=True)[:40],
                      **rate_stats(usd_hits, len(usd_scored))),
        regime=dict(scored=len(persisted), pending=sum(1 for r in regime_rows if r.get('persisted') is None),
                    hits=persist_hits, events=sorted(regime_rows, key=lambda r: r.get('frozenAt') or '', reverse=True)[:24],
                    note='Regime persistence is whether the next live score kept the same quadrant. Subsequent broad-dollar moves are descriptive.',
                    **persist_stats),
        fxPairs=_pack(fx_rows),
    )


def empty_report():
    blank = dict(scored=0, pending=0, hits=0, hitRate=None, hitLow=None, hitHigh=None, smallSample=True, events=[])
    return dict(usdScore=dict(blank), regime=dict(blank, note='Regime persistence is scored after the next month begins.'),
                fxPairs=dict(blank))


def update_and_report(data=None, now=None):
    now = now or datetime.now(timezone.utc)
    if data and data.get('mode') == 'current':
        try:
            freeze_month(data, now=now)
        except Exception:
            pass
    if not LEDGER.exists():
        return empty_report()
    with ledger() as store:
        try:
            _score_usd(store, now)
            _score_regime(store, data, now)
            _score_fx(store, now)
        except Exception:
            pass
        return report_from_store(store)
