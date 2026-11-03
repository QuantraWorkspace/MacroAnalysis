"""Fed net liquidity (WALCL - WTREGEN - RRPONTSYD, $bn, weekly) plus a rule-based macro regime panel.

Regime legs (each shown with its input, so the label is auditable):
  liquidity  = net liquidity 13-week change sign
  real rates = 10y TIPS 1-month change sign
  dollar     = broad USD 1-month % change sign
  risk       = VIX above REGIME_VIX_RISK_OFF and S&P 500 1-month change < 0 -> risk-off
"""
from datetime import date, timedelta
import json
import sys

from config import FRED_SERIES_URL, LIQUIDITY_SERIES, LIQUIDITY_TTL_H, REGIME_VIX_RISK_OFF
from series_util import asof, fred_rows, gold_daily
from series_registry import BROAD_USD, REAL_YIELD_10Y, SP500, VIX


def net_liquidity(assets, tga, rrp):
    """Align on WALCL (Wednesday) dates; WALCL and WTREGEN are $m, RRPONTSYD is $bn."""
    out = []
    for d, a in assets:
        t, r = asof(tga, d), asof(rrp, d)
        if t is None or r is None:
            continue
        out.append((d, round(a / 1000 - t / 1000 - r, 1)))
    return out


def change(rows, days):
    if not rows:
        return None
    then = asof(rows, (date.fromisoformat(rows[-1][0]) - timedelta(days=days)).isoformat())
    return None if then is None else rows[-1][1] - then


def corr(a, b):
    n = len(a)
    if n < 8:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a) ** .5
    vb = sum((y - mb) ** 2 for y in b) ** .5
    return round(sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (va * vb), 2) if va and vb else None


def build(net, gold, spx, real, usd, vix):
    if len(net) < 14:
        return dict(available=False, reason='Not enough weekly observations for net liquidity.')
    c13 = change(net, 91)
    weekly = net[-104:]
    def co_moves(other):
        xs, ys = [], []
        for (d0, n0), (d1, n1) in zip(weekly, weekly[1:]):
            o0, o1 = asof(other, d0), asof(other, d1)
            if o0 and o1:
                xs.append(n1 - n0); ys.append(o1 / o0 - 1)
        return corr(xs, ys)
    real_c, usd_c, spx_c = change(real, 30), change(usd, 30), change(spx, 30)
    usd_pct = None if usd_c is None or not usd else usd_c / (usd[-1][1] - usd_c) * 100
    spx_pct = None if spx_c is None or not spx else spx_c / (spx[-1][1] - spx_c) * 100
    vix_last = vix[-1][1] if vix else None
    legs = [
        dict(id='liquidity', label='Liquidity', state=None if c13 is None else 'expanding' if c13 > 0 else 'draining', input=f'{c13:+.0f} $bn over 13w' if c13 is not None else 'unavailable'),
        dict(id='real', label='Real rates', state=None if real_c is None else 'falling' if real_c < 0 else 'rising', input=f'{real_c:+.2f} pp 1m (DFII10)' if real_c is not None else 'unavailable'),
        dict(id='dollar', label='Dollar', state=None if usd_pct is None else 'weaker' if usd_pct < 0 else 'stronger', input=f'{usd_pct:+.2f}% 1m (DTWEXBGS)' if usd_pct is not None else 'unavailable'),
        dict(id='risk', label='Risk appetite', state=None if vix_last is None or spx_pct is None else 'risk-off' if vix_last > REGIME_VIX_RISK_OFF and spx_pct < 0 else 'risk-on',
             input=f'VIX {vix_last:.1f}, S&P {spx_pct:+.1f}% 1m' if vix_last is not None and spx_pct is not None else 'unavailable'),
    ]
    tail = sum(1 for l in legs if l['state'] in ('expanding', 'falling', 'weaker'))
    head = sum(1 for l in legs if l['state'] in ('draining', 'rising', 'stronger'))
    label = 'Gold tailwinds dominate' if tail >= 2 and tail > head else 'Gold headwinds dominate' if head >= 2 and head > tail else 'Mixed'
    r1 = lambda x: None if x is None else round(x, 1)
    return dict(available=True, date=net[-1][0], value=net[-1][1], change4w=r1(change(net, 28)), change13w=r1(c13),
                spark=[v for _, v in net[-104:]], corrGold=co_moves(gold), corrSpx=co_moves(spx), regime=label, legs=legs,
                sources={k: FRED_SERIES_URL.format(v) for k, v in LIQUIDITY_SERIES.items()},
                note='Weekly. Correlations = weekly changes over 2y, descriptive only. Regime = count of gold tailwind vs headwind legs (liquidity, real rates, dollar).')


def fetch():
    s = {k: fred_rows(v, 1200)[0] for k, v in LIQUIDITY_SERIES.items()}
    net = net_liquidity(s['assets'], s['tga'], s['rrp'])
    gold = gold_daily()[0]
    other = {k: fred_rows(v, 800)[0] for k, v in dict(spx=SP500, real=REAL_YIELD_10Y, usd=BROAD_USD, vix=VIX).items()}
    return build(net, gold, **other)


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    print(json.dumps(cached_or_fetch('liquidity', fetch, LIQUIDITY_TTL_H, '--refresh' in sys.argv), allow_nan=False))
