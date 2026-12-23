"""One gold series for every backtest: Yahoo GC=F daily closes -> month-end closes -> month returns.

GC=F is the continuous front-month COMEX future: contract rolls add small jumps (roughly the carry, a few tenths of a
percent) that are not spot moves. Monthly bars from Yahoo skip months, so we always build months from daily closes and
only compute a return when the immediately previous month exists. Returns are simple % changes; the backtest
compounds them for equity and drawdown.
"""
from datetime import date
import json

from config import GOLD_DAILY_TTL_H, GOLD_DAILY_URL, UA_YAHOO


def fetch_daily():
    from datetime import datetime, timezone
    from http_util import http_get
    r = json.loads(http_get(GOLD_DAILY_URL.format(now=int(datetime.now(timezone.utc).timestamp())), timeout=40, headers={'User-Agent': UA_YAHOO}))['chart']['result'][0]
    closes = r['indicators']['quote'][0]['close']
    out = [[datetime.fromtimestamp(t, timezone.utc).date().isoformat(), float(c)] for t, c in zip(r['timestamp'], closes) if c is not None]
    if len(out) < 1000:
        raise ValueError('GC=F daily history too short.')
    return out


def daily():
    import sys
    from feed_cache import cached_or_fetch
    # Honor --refresh so nested GC=F history rebuilds under MACRO_WEB_MODE.
    rows = cached_or_fetch('gold-daily-gcf', fetch_daily, GOLD_DAILY_TTL_H, force='--refresh' in sys.argv)
    if isinstance(rows, dict):
        return None, rows.get('error') or rows.get('offlineReason') or 'unavailable'
    return rows, None


def month_end_closes(rows, through=None):
    """{YYYY-MM: (last trading date, close)} for complete months only (month < `through`, a YYYY-MM)."""
    out = {}
    for d, c in rows:
        out[d[:7]] = (d, c)
    if through:
        out = {m: v for m, v in out.items() if m < through}
    return out


def prev_month(m):
    y, mo = int(m[:4]), int(m[5:7])
    return f'{y - 1}-12' if mo == 1 else f'{y}-{mo - 1:02d}'


def monthly_returns(rows, through=None):
    """{YYYY-MM: % return close(M)/close(M-1) - 1}, only where M-1 exists (no multi-month 'monthly' returns)."""
    ends = month_end_closes(rows, through)
    return {m: round((c / ends[prev_month(m)][1] - 1) * 100, 3) for m, (_, c) in ends.items() if prev_month(m) in ends}


def current_month():
    return date.today().strftime('%Y-%m')
