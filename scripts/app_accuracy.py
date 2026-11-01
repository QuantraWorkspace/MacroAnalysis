"""Frozen prospective indicator forecasts and descriptive technical zone outcomes."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import fcntl
import json
import math
import secrets
from technical_structure import SECONDS
from gold_bias import (
    compute_from_series, classify_return, monthly_gold_returns,
    calendar_month, backtest, vintage_cutoff, should_freeze,
)

from config import ANALYTICS_DIR
LEDGER = ANALYTICS_DIR / 'outcomes.json'
BACKTEST_CACHE = ANALYTICS_DIR / 'gold_bias_backtest_pit.json'   # v14: point-in-time (old look-ahead cache ignored)

@contextmanager
def ledger():
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(LEDGER.read_text()) if LEDGER.exists() else {'version': 1, 'indicators': {}, 'technical': {}, 'goldBias': {}}
        data.setdefault('indicators', {})
        data.setdefault('technical', {})
        data.setdefault('goldBias', {})
        yield data
        temp = LEDGER.with_suffix('.tmp')
        temp.write_text(json.dumps(data, allow_nan=False))
        temp.replace(LEDGER)


def parse_time(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def freeze_forecast(result, data):
    """Only newly generated predictions for observations absent from their inputs."""
    series = {s['id']: s for s in data['series']}
    with ledger() as store:
        for p in result['predictions']:
            s = series.get(p['id'])
            if not s or not s['points'] or p['target_date'] <= s['points'][-1][0]: continue
            if not all(finite(p.get(k)) for k in ('estimate', 'baseline')): continue
            key = f"{p['id']}:{p['target_date']}"
            if key in store['indicators']: continue
            store['indicators'][key] = dict(id=p['id'], name=p['name'], unit=p['unit'],
                targetDate=p['target_date'], predictedAt=result['generatedAt'],
                estimate=p['estimate'], baseline=p['baseline'], derived=p.get('derived',False),
                dataFingerprint=result.get('dataFingerprint'), lastDate=p.get('last_date'), lastValue=p.get('last_value'), actual=None)


def freeze_technical(result, inputs=None):
    key = secrets.token_hex(12)
    with ledger() as store:
        store['technical'][key] = dict(id=key, timeframe=result['timeframe'], asOf=result['asOf'],
            analyzedAt=result['analyzedAt'], bias=result['bias'], candleCount=result['candleCount'],
            zones=[{**z, 'outcome':'pending', 'firstTouch':None, 'invalidatedAt':None} for z in result['zones']],
            evaluatedBars=0, lastEvaluatedAt=None, coverage='pending',
            dataFingerprint=result.get('dataFingerprint'), inputs=inputs)
    return key


def observe_market(market):
    """Evaluate only closed bars beginning after the saved analysis finished.

    Zone interactions are descriptive, not trades or a win-rate estimate. When
    a bar touches and invalidates a zone, no intrabar order is inferred.
    """
    if market.get('stale'): return
    if market.get('timeframe') == '1d':
        observe_gold_bias(market)
    if not LEDGER.exists(): return
    timeframe=market['timeframe']
    with ledger() as store:
        for row in store['technical'].values():
            if row['timeframe'] != timeframe: continue
            completed=datetime.fromisoformat(row['analyzedAt'])
            eligible=[c for c in market['closedCandles'] if datetime.fromisoformat(c['time']) >= completed]
            if not eligible: continue
            first=datetime.fromisoformat(eligible[0]['time'])
            if row['lastEvaluatedAt']:
                previous=datetime.fromisoformat(row['lastEvaluatedAt'])
                eligible=[c for c in eligible if datetime.fromisoformat(c['time']) > previous]
                if not eligible: continue
                if datetime.fromisoformat(eligible[0]['time'])-previous > timedelta(seconds=SECONDS[timeframe]):
                    row['coverage']='gaps'
            elif (first-completed).total_seconds() > SECONDS[timeframe]*2:
                row['coverage']='gaps'
            if row['coverage']=='pending': row['coverage']='observed'
            for c in eligible:
                if row['lastEvaluatedAt'] and datetime.fromisoformat(c['time'])-datetime.fromisoformat(row['lastEvaluatedAt']) > timedelta(seconds=SECONDS[timeframe]): row['coverage']='gaps'
                for z in row['zones']:
                    if z['invalidatedAt']: continue
                    touched=c['low'] <= z['high'] and c['high'] >= z['low']
                    invalid=c['close'] < z['invalidation'] if z['direction']=='bullish' else c['close'] > z['invalidation']
                    if touched and not z['firstTouch']: z['firstTouch']=c['time']
                    if invalid:
                        z['invalidatedAt']=c['time']; z['outcome']='invalidated'
                    elif touched: z['outcome']='touched'
                row['evaluatedBars']+=1
                row['lastEvaluatedAt']=c['time']


def freeze_gold_bias(payload=None, data=None):
    """Freeze one monthly gold bias. First freeze for a month wins."""
    result = payload
    if result is None and data and data.get('mode') == 'current':
        result = compute_from_series(data.get('series') or [])
    if not isinstance(result, dict):
        raise ValueError('Invalid gold bias snapshot.')
    month = result.get('month')
    bias = result.get('bias')
    if not isinstance(month, str) or not month or bias not in ('bullish', 'bearish', 'choppy', 'unavailable'):
        raise ValueError('Invalid gold bias snapshot.')
    if bias == 'unavailable' or not finite(result.get('net')):
        return None
    # Require at least one primary gold driver so thin snapshots do not create ledger noise.
    driver_ids = {item.get('id') for item in (result.get('items') or []) if isinstance(item, dict)}
    if 'tips' not in driver_ids and 'usd' not in driver_ids:
        return None
    # Weak / choppy setups stay display-only — live ledger tracks medium+ edge filters.
    if not should_freeze(result):
        return None
    with ledger() as store:
        if month in store['goldBias']:
            return store['goldBias'][month]
        strength = result.get('strength')
        if strength not in ('weak', 'medium', 'strong', None):
            strength = None
        row = dict(
            month=month, bias=bias, label=result.get('label') or bias.upper(),
            net=float(result['net']), strength=strength,
            vintage=result.get('vintage'),
            source=result.get('source') or 'observed',
            frozenAt=result.get('frozenAt') or datetime.now(timezone.utc).isoformat(),
            items=[{k: item.get(k) for k in ('id', 'name', 'value', 'change', 'score')}
                   for item in (result.get('items') or []) if isinstance(item, dict)][:12],
            actualBias=None, actualReturn=None, hit=None, scoredAt=None)
        store['goldBias'][month] = row
        return row


def observe_gold_bias(market):
    """Score frozen monthly biases once the calendar month has completed."""
    if market.get('stale') or market.get('timeframe') != '1d':
        return
    returns = monthly_gold_returns(market.get('closedCandles') or market.get('candles') or [])
    if not returns or not LEDGER.exists():
        return
    current = calendar_month()
    with ledger() as store:
        for month, row in store['goldBias'].items():
            if row.get('actualBias') is not None or month >= current:
                continue
            ret = returns.get(month)
            actual = classify_return(ret)
            if actual is None:
                continue
            row.update(actualBias=actual, actualReturn=ret, hit=(row.get('bias') == actual),
                       scoredAt=datetime.now(timezone.utc).isoformat())


def _rate_stats(hits, n):
    from gold_bias import rate_stats
    return rate_stats(hits, n)


def gold_bias_report(rows, historical=None):
    scored = [r for r in rows if r.get('actualBias') is not None]
    pending = [r for r in rows if r.get('actualBias') is None]
    hits = sum(1 for r in scored if r.get('hit'))
    return dict(
        scored=len(scored), pending=len(pending),
        **_rate_stats(hits, len(scored)),
        events=sorted(rows, key=lambda r: r['month'], reverse=True)[:36],
        historical=historical)


def load_backtest_cache(max_age_hours=24):
    if not BACKTEST_CACHE.exists():
        return None
    try:
        payload = json.loads(BACKTEST_CACHE.read_text())
        generated = parse_time(payload['generatedAt'])
        if datetime.now(timezone.utc) - generated > timedelta(hours=max_age_hours):
            return None
        return payload.get('result')
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def save_backtest_cache(result):
    BACKTEST_CACHE.parent.mkdir(parents=True, exist_ok=True)
    temp = BACKTEST_CACHE.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(generatedAt=datetime.now(timezone.utc).isoformat(), result=result), allow_nan=False))
    temp.replace(BACKTEST_CACHE)


def fetch_gold_monthly_points():
    """Monthly GC=F closes from Yahoo Finance (keyless chart API)."""
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen
    params = urlencode(dict(interval='1mo', range='max'))
    url = 'https://query1.finance.yahoo.com/v8/finance/chart/GC%3DF?' + params
    request = Request(url, headers={'User-Agent': 'Quantra/1.0', 'Accept': 'application/json'})
    with urlopen(request, timeout=30) as response:
        raw = json.loads(response.read(2_000_000).decode('utf-8'))
    result = raw['chart']['result'][0]
    stamps = result['timestamp']
    closes = result['indicators']['quote'][0]['close']
    points = []
    for stamp, close in zip(stamps, closes):
        if close is None or not finite(close):
            continue
        month = datetime.fromtimestamp(stamp, timezone.utc).strftime('%Y-%m-01')
        points.append([month, float(close)])
    if len(points) < 24:
        raise ValueError('Insufficient gold monthly history.')
    return points


def gold_month_end_points():
    """[[YYYY-MM-01, month-end close]] for complete months from GC=F daily closes (gaps-free monthly returns)."""
    import gold_series
    rows, err = gold_series.daily()
    if rows is None:
        raise RuntimeError(f'Gold daily history unavailable: {err}')
    ends = gold_series.month_end_closes(rows, gold_series.current_month())
    return [[f'{m}-01', c] for m, (_, c) in sorted(ends.items())]


def historical_gold_backtest(series_list):
    """Month-start vintage backtest vs monthly GC=F (cached ~24h).

    Point-in-time when FRED_API_KEY is available: ALFRED first releases, each counted from the month it was published,
    so a month's call only uses data that existed at the start of that month. Without a key the renderer's revised series
    are used and the result is flagged lookAhead (revisions + release-date look-ahead)."""
    cached = load_backtest_cache()
    if cached is not None:
        return cached
    try:
        from signal_history import alfred_series
        pit, prov = alfred_series()
        points = gold_month_end_points()
        end = vintage_cutoff(calendar_month())
        from config import BACKTEST_START_MONTH
        use = pit if pit is not None else series_list
        result = backtest(use, points, start_month=BACKTEST_START_MONTH, end_month=end, freeze_only=True)
        all_dir = backtest(use, points, start_month=BACKTEST_START_MONTH, end_month=end, freeze_only=False)
        result['source'] = 'Yahoo GC=F daily → month-end closes · change-led · medium+ freezes'
        result['events'] = result.get('events') or []
        result['allDirectionalHitRate'] = all_dir.get('directionalHitRate')
        result['allDirectionalMonths'] = all_dir.get('directionalMonths')
        result['allHitRate'] = all_dir.get('hitRate')               # every month, 3 classes, any strength
        result['allMonths'] = all_dir.get('months')
        result['pointInTime'] = pit is not None
        result['provenance'] = prov
        if pit is not None:
            old = backtest(series_list, points, start_month=BACKTEST_START_MONTH, end_month=end, freeze_only=False)
            result['lookAheadDirectionalHitRate'] = old.get('directionalHitRate')
            result['lookAheadDirectionalMonths'] = old.get('directionalMonths')
            result['dataNote'] = 'Point-in-time: ALFRED first releases, each counted from the month it was published.'
        else:
            result['dataNote'] = 'Look-ahead: revised data, and prior-month releases are used before they were published. Add FRED_API_KEY for a point-in-time record.'
        save_backtest_cache(result)
        return result
    except Exception:
        return None


def report(data=None):
    if data and data.get('mode') == 'current':
        try:
            freeze_gold_bias(data=data)
        except ValueError:
            pass
    # Score completed months when daily gold history is available.
    try:
        pending = False
        if LEDGER.exists():
            with ledger() as store:
                current = calendar_month()
                pending = any(month < current and row.get('actualBias') is None for month, row in store['goldBias'].items())
        if pending:
            from gold_market_data import fetch_gold
            fetch_gold('1d')  # observe_market scores completed gold-bias months
    except Exception:
        pass
    if LEDGER.exists():
        with ledger() as store:
            if data and data.get('mode') == 'current':
                series={s['id']:s for s in data['series']}
                for row in store['indicators'].values():
                    s=series.get(row['id'])
                    if row['actual'] is not None or not s or s.get('status')=='refresh_failed': continue
                    actual=next((p[1] for p in s['points'] if p[0]==row['targetDate']),None)
                    observed=s.get('retrievedAt')
                    if finite(actual) and observed and parse_time(observed) > parse_time(row['predictedAt']):
                        row.update(actual=actual, actualRecordedAt=datetime.now(timezone.utc).isoformat(), actualRetrievedAt=observed, source=s.get('url'))
            indicators=list(store['indicators'].values())
            technical=[{k:v for k,v in row.items() if k != 'inputs'} for row in store['technical'].values()]
            gold_rows=list(store['goldBias'].values())
    else: indicators=[];technical=[];gold_rows=[]
    groups={}
    for row in indicators:
        key=(row['id'],row['unit'])
        g=groups.setdefault(key,dict(id=row['id'],name=row['name'],unit=row['unit'],derived=row['derived'],scored=0,pending=0,mae=0,baselineMae=0,bias=0))
        if row['actual'] is None: g['pending']+=1;continue
        g['scored']+=1;g['mae']+=abs(row['estimate']-row['actual']);g['baselineMae']+=abs(row['baseline']-row['actual']);g['bias']+=row['estimate']-row['actual']
    for g in groups.values():
        for field in ('mae','baselineMae','bias'): g[field]=g[field]/g['scored'] if g['scored'] else None
    historical = None
    if data and data.get('mode') == 'current' and data.get('series'):
        historical = historical_gold_backtest(data['series'])
    from accuracy import report as calendar_report
    return dict(calendar=calendar_report(), indicators=dict(groups=list(groups.values()),
        scored=sum(g['scored'] for g in groups.values()),pending=sum(g['pending'] for g in groups.values()),
        events=sorted(indicators,key=lambda r:r['predictedAt'],reverse=True)[:100]),
        technical=dict(total=len(technical),events=sorted(technical,key=lambda r:r['analyzedAt'],reverse=True)[:50]),
        goldBias=gold_bias_report(gold_rows, historical=historical),
        generatedAt=datetime.now(timezone.utc).isoformat())

if __name__=='__main__':
    import sys
    action = sys.argv[1] if len(sys.argv) > 1 else 'report'
    try:
        if action == 'freeze-gold-bias':
            payload = json.loads(sys.stdin.read(20000) or '{}')
            row = freeze_gold_bias(payload=payload)
            print(json.dumps({'success': True, 'row': row}, allow_nan=False))
        else:
            from database import get_macro_snapshot
            print(json.dumps(report(get_macro_snapshot('current')), allow_nan=False))
    except ValueError as error:
        print(json.dumps({'error': str(error)}))
    except Exception:
        print(json.dumps({'error': 'Accuracy dashboard could not read saved outcomes.'}))
