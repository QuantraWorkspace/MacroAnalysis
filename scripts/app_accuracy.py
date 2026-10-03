"""Frozen prospective indicator forecasts and descriptive technical zone outcomes."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
import fcntl
import json
import math
import secrets
from technical_structure import SECONDS

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / '.local' / 'analytics' / 'outcomes.json'

@contextmanager
def ledger():
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(LEDGER.read_text()) if LEDGER.exists() else {'version': 1, 'indicators': {}, 'technical': {}}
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
    if market.get('stale') or not LEDGER.exists(): return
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


def report(data=None):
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
    else: indicators=[];technical=[]
    groups={}
    for row in indicators:
        key=(row['id'],row['unit'])
        g=groups.setdefault(key,dict(id=row['id'],name=row['name'],unit=row['unit'],derived=row['derived'],scored=0,pending=0,mae=0,baselineMae=0,bias=0))
        if row['actual'] is None: g['pending']+=1;continue
        g['scored']+=1;g['mae']+=abs(row['estimate']-row['actual']);g['baselineMae']+=abs(row['baseline']-row['actual']);g['bias']+=row['estimate']-row['actual']
    for g in groups.values():
        for field in ('mae','baselineMae','bias'): g[field]=g[field]/g['scored'] if g['scored'] else None
    from accuracy import report as calendar_report
    return dict(calendar=calendar_report(), indicators=dict(groups=list(groups.values()),
        scored=sum(g['scored'] for g in groups.values()),pending=sum(g['pending'] for g in groups.values()),
        events=sorted(indicators,key=lambda r:r['predictedAt'],reverse=True)[:100]),
        technical=dict(total=len(technical),events=sorted(technical,key=lambda r:r['analyzedAt'],reverse=True)[:50]),
        generatedAt=datetime.now(timezone.utc).isoformat())

if __name__=='__main__':
    from database import get_macro_snapshot
    try: print(json.dumps(report(get_macro_snapshot('current')),allow_nan=False))
    except Exception: print(json.dumps({'error':'Accuracy dashboard could not read saved outcomes.'}))
