"""CFTC Commitments of Traders: speculative (non-commercial) net positioning percentile vs COT_LOOKBACK_YEARS.

Legacy futures-only report via the CFTC Socrata API (no key). Flags: >= COT_EXTREME_HIGH = crowded long,
<= COT_EXTREME_LOW = crowded short. Positioning is descriptive: extremes can persist.
"""
from datetime import date, timedelta
import json
import sys
from urllib.parse import urlencode

from config import COT_EXTREME_HIGH, COT_EXTREME_LOW, COT_LOOKBACK_YEARS, COT_MARKETS, COT_SOURCE_URL, COT_TTL_H, COT_URL
from series_util import percentile


def query_url(since):
    codes = ','.join(f"'{c}'" for c in COT_MARKETS.values())
    q = {'$select': 'cftc_contract_market_code,market_and_exchange_names,report_date_as_yyyy_mm_dd,'
                    'noncomm_positions_long_all,noncomm_positions_short_all,open_interest_all',
         '$where': f"cftc_contract_market_code in({codes}) AND report_date_as_yyyy_mm_dd >= '{since}'",
         '$order': 'report_date_as_yyyy_mm_dd ASC', '$limit': '5000'}
    return f'{COT_URL}?{urlencode(q)}'


def build(rows, today=None):
    by = {}
    for r in rows:
        try:
            net = float(r['noncomm_positions_long_all']) - float(r['noncomm_positions_short_all'])
            by.setdefault(r['cftc_contract_market_code'], []).append((r['report_date_as_yyyy_mm_dd'][:10], net, float(r['open_interest_all']), r['market_and_exchange_names']))
        except (KeyError, TypeError, ValueError):
            continue
    out = []
    for asset, code in COT_MARKETS.items():
        hist = sorted(by.get(code, []))
        if len(hist) < 26:
            out.append(dict(asset=asset, code=code, available=False, reason='Fewer than 26 weekly reports returned.'))
            continue
        d, net, oi, name = hist[-1]
        pct = percentile([h[1] for h in hist], net)
        flag = 'crowded long' if pct >= COT_EXTREME_HIGH else 'crowded short' if pct <= COT_EXTREME_LOW else None
        out.append(dict(asset=asset, code=code, available=True, market=name.split(' - ')[0].title(), date=d, net=int(net),
                        netPctOi=round(net / oi * 100, 1) if oi else None, change1w=int(net - hist[-2][1]),
                        percentile=pct, flag=flag, weeks=len(hist), spark=[int(h[1]) for h in hist[-52:]]))
    return dict(asOf=max((o['date'] for o in out if o.get('available')), default=None), lookbackYears=COT_LOOKBACK_YEARS,
                high=COT_EXTREME_HIGH, low=COT_EXTREME_LOW, markets=out, source=COT_SOURCE_URL,
                note='Non-commercial (speculator) net futures position; report as of Tuesday, released Friday.')


def fetch():
    from http_util import http_get
    since = (date.today() - timedelta(days=365 * COT_LOOKBACK_YEARS)).isoformat()
    return build(json.loads(http_get(query_url(since), timeout=40)))


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    print(json.dumps(cached_or_fetch('cot', fetch, COT_TTL_H, '--refresh' in sys.argv), allow_nan=False))
