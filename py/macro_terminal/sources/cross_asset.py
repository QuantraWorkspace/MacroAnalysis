"""Cross-asset context: levels, 1d/1w/1m changes and rolling correlation of daily returns with gold."""
from datetime import date, datetime, timedelta, timezone
import json
import math
import sys

from config import CROSS_RATIOS, CROSS_RATIO_PCTL_DAYS, UA_YAHOO, YAHOO_CHART_URL, YAHOO_QUOTE_URL, FX_LEVEL_SERIES, RANGE_DAYS, CROSS_ASSETS, CROSS_ASSET_TTL_H, CROSS_CORR_DAYS, CROSS_LOOKBACK_DAYS, FRED_SERIES_URL, XAUS_CHART_URL


def value_on_or_before(rows, day):
    prior = [r for r in rows if r[0] <= day]
    return prior[-1] if prior else None


def changes(rows, diff=False):
    """Change of the latest value vs the value ~N calendar days earlier (absolute if diff, else %)."""
    if not rows:
        return {}
    d, v = rows[-1]
    out = {}
    for label, days in CROSS_LOOKBACK_DAYS.items():
        ref = rows[-2] if label == '1d' and len(rows) > 1 else value_on_or_before(rows, (date.fromisoformat(d) - timedelta(days=days)).isoformat())
        if not ref or ref[0] == d or (not diff and not ref[1]):
            out[label] = None
        else:
            out[label] = round(v - ref[1], 4) if diff else round((v / ref[1] - 1) * 100, 3)
    return out


def returns(rows, diff=False):
    return {d: (v - p if diff else (v / p - 1)) for (_, p), (d, v) in zip(rows, rows[1:]) if diff or p}


def correlation(a, b, window=CROSS_CORR_DAYS):
    days = sorted(set(a) & set(b))[-window:]
    if len(days) < max(10, window // 3):
        return None, len(days)
    x, y = [a[d] for d in days], [b[d] for d in days]
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sx = math.sqrt(sum((i - mx) ** 2 for i in x))
    sy = math.sqrt(sum((j - my) ** 2 for j in y))
    if not sx or not sy:
        return None, len(days)
    return round(sum((i - mx) * (j - my) for i, j in zip(x, y)) / (sx * sy), 3), len(days)


def mean_abs_move(rows, days=RANGE_DAYS):
    tail = rows[-(days + 1):]
    moves = [abs(b[1] - a[1]) for a, b in zip(tail, tail[1:])]
    return round(sum(moves) / len(moves), 6) if len(moves) >= days // 2 else None


def ratio(spec, series):
    """Daily ratio of two series on common dates, with 1m change and percentile over CROSS_RATIO_PCTL_DAYS."""
    a, b = dict(series.get(spec['num']) or []), dict(series.get(spec['den']) or [])
    days = sorted(set(a) & set(b))
    base = dict(id=spec['id'], name=spec['name'], note=spec.get('note'))
    if len(days) < 30:
        return {**base, 'available': False, 'reason': f"Needs daily {spec['num']} and {spec['den']} on common dates."}
    rows = [(d, a[d] / b[d] * spec['scale']) for d in days if b[d]]
    cutoff = (date.fromisoformat(rows[-1][0]) - timedelta(days=CROSS_RATIO_PCTL_DAYS)).isoformat()
    window = [v for d, v in rows if d >= cutoff]
    last = rows[-1][1]
    pct = round(sum(1 for v in window if v <= last) / len(window) * 100)
    return {**base, 'available': True, 'date': rows[-1][0], 'value': round(last, 4), 'changes': changes(rows),
            'percentile': pct, 'percentileDays': CROSS_RATIO_PCTL_DAYS, 'spark': [round(v, 4) for _, v in rows[-120:]]}


def parse_yahoo_chart(text):
    r = json.loads(text)['chart']['result'][0]
    closes = r['indicators']['quote'][0]['close']
    return [(datetime.fromtimestamp(t, timezone.utc).date().isoformat(), float(c)) for t, c in zip(r['timestamp'], closes) if c is not None]


def gold_quote(rows, reason=None, source=None):
    """Latest close, 1d/1w/1m changes, and availability for one gold series."""
    out = dict(available=bool(rows), date=rows[-1][0] if rows else None,
               value=rows[-1][1] if rows else None, changes=changes(rows) if rows else {},
               meanMove=mean_abs_move(rows) if rows else None, reason=reason)
    if source:
        out['source'] = source
    return out


def build(series, gold_rows, errors=None, today=None, fx=None, gold_futures=None):
    """series: {asset id: rows}; pure."""
    errors = errors or {}
    gold_ret = returns(gold_rows) if gold_rows else {}
    out = []
    for spec in CROSS_ASSETS:
        rows = series.get(spec['id'])
        if not series.get(spec['id']) and spec.get('fallback') and series.get(spec['id'] + ':fallback'):
            spec = {**spec, **spec['fallback']}
            rows = series[spec['id'] + ':fallback']
        base = dict(id=spec['id'], name=spec['name'], unit=spec['unit'], series=spec['series'], note=spec.get('note'),
                    provider='Yahoo' if spec['source'] == 'yahoo' else 'FRED',
                    url=YAHOO_QUOTE_URL.format(spec['series']) if spec['source'] == 'yahoo' else FRED_SERIES_URL.format(spec['series']))
        if not rows:
            out.append({**base, 'available': False, 'reason': errors.get(spec['id'], 'No observations returned.')})
            continue
        diff = spec.get('diff', False)
        monthly = spec.get('monthly', False)
        corr, n = correlation(returns(rows, diff), gold_ret) if gold_ret and not monthly else (None, 0)
        chg = changes(rows, diff)
        if monthly:   # only a month-on-month change is meaningful
            chg = {'1d': None, '1w': None, '1m': round((rows[-1][1] / rows[-2][1] - 1) * 100, 3) if len(rows) > 1 and rows[-2][1] else None}
        out.append({**base, 'available': True, 'date': rows[-1][0], 'value': rows[-1][1], 'changes': chg,
                    'changeKind': 'abs' if diff else 'pct', 'goldCorr': corr, 'corrDays': n,
                    'corrNote': 'monthly series; daily correlation not computed' if monthly else None})
    gold = gold_quote(gold_rows, errors.get('gold'))
    gold_fut = gold_quote(gold_futures, errors.get('goldFutures'), source='GC=F')
    fx_out = {}
    for pair, spec in FX_LEVEL_SERIES.items():
        r = (fx or {}).get(pair)
        fx_out[pair] = dict(available=True, date=r[-1][0], value=r[-1][1], meanMove=mean_abs_move(r), series=spec['series'],
                            url=FRED_SERIES_URL.format(spec['series'])) if r else dict(available=False, reason=errors.get(pair, 'No observations returned.'), series=spec['series'])
    ratios = [ratio(r, {**series, 'gold': gold_rows}) for r in CROSS_RATIOS]
    return dict(builtAt=datetime.now(timezone.utc).isoformat(timespec='seconds'), corrDays=CROSS_CORR_DAYS, rangeDays=RANGE_DAYS,
                gold=gold, goldFutures=gold_fut, assets=out, fx=fx_out, ratios=ratios,
                fxNote='FX levels are Fed H.10 noon rates via FRED (published with about a week of lag); crosses are not covered.')


def fetch_all():
    from feed_cache import with_cache
    from fx_scorecards import _get
    series, errors = {}, {}

    def fetch(spec):
        if spec['source'] == 'yahoo':
            from urllib.request import Request
            from http_util import open_url
            with open_url(Request(YAHOO_CHART_URL.format(spec['series']), headers={'User-Agent': UA_YAHOO}), timeout=20) as r:
                return parse_yahoo_chart(r.read().decode())
        from live_data import fetch_fred
        return fetch_fred(spec['series'], min_rows=1, keep_future=True)['rows']

    cutoff = (date.today() - timedelta(days=800)).isoformat()
    for spec in CROSS_ASSETS:
        for sid, sp in [(spec['id'], spec)] + ([(spec['id'] + ':fallback', {**spec, **spec['fallback']})] if spec.get('fallback') else []):
            if sid.endswith(':fallback') and series.get(spec['id']):
                break
            try:
                rows, _ = with_cache(f'cross-{sp["series"]}', lambda s=sp: fetch(s) or (_ for _ in ()).throw(ValueError('empty')))
                series[sid] = [r for r in rows if r[0] >= cutoff]
            except Exception as e:
                errors[spec['id']] = f'{"Yahoo" if sp["source"] == "yahoo" else "FRED"} {sp["series"]}: {e if isinstance(e, ValueError) else "download failed"}'
    fx = {}
    for pair, spec in FX_LEVEL_SERIES.items():
        try:
            from live_data import fetch_fred
            rows, _ = with_cache(f'cross-{spec["series"]}', lambda s=spec: fetch_fred(s['series'], min_rows=1, keep_future=True)['rows'] or (_ for _ in ()).throw(ValueError('empty')))
            fx[pair] = rows[-60:]
        except Exception as e:
            errors[pair] = f'FRED {spec["series"]}: {e if isinstance(e, ValueError) else "download failed"}'
    gold = []
    try:
        raw, _ = with_cache('cross-gold', lambda: json.loads(_get(XAUS_CHART_URL + 'symbol=xau&interval=1d&range=2y')))
        gold = [(datetime.fromtimestamp(p['t'], timezone.utc).date().isoformat(), float(p['c'])) for p in raw.get('points', []) if p.get('c') is not None]
    except Exception as e:
        errors['gold'] = f'XAUS gold daily: {e if isinstance(e, ValueError) else "download failed"}'
    gold_futures = []
    try:
        from gold_series import daily as gold_daily_gcf
        rows, err = gold_daily_gcf()
        if err or not rows:
            errors['goldFutures'] = err or 'GC=F daily history unavailable'
        else:
            gold_futures = [(r[0], float(r[1])) for r in rows if r and r[1] is not None]
    except Exception as e:
        errors['goldFutures'] = f'GC=F gold daily: {e if isinstance(e, ValueError) else "download failed"}'
    return build(series, gold, errors, fx=fx, gold_futures=gold_futures)


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    print(json.dumps(cached_or_fetch('cross-asset', fetch_all, CROSS_ASSET_TTL_H, '--refresh' in sys.argv), allow_nan=False))
