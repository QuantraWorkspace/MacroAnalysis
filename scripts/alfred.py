"""ALFRED real-time vintages for an honest (no look-ahead) backtest.

Needs a free FRED API key as FRED_API_KEY in the environment or .env. Without it the payload says
so and nothing is fetched. With it, 'alfred.py <series> [start]' returns, for each month, the value
that was first published (the vintage available at the time) next to today's revised value.
"""
from datetime import date
import json
import sys
from urllib.parse import urlencode

from config import ALFRED_KEY_URL, ALFRED_OBS_URL
from env_util import env_value


def status():
    has = bool(env_value('FRED_API_KEY'))
    return dict(available=has, keyUrl=ALFRED_KEY_URL,
                notice=None if has else 'Honest backtest needs a free FRED API key: add FRED_API_KEY=... to .env, then refresh.')


def first_release(observations):
    """observations rows have date, realtime_start, value; keep the earliest vintage per date."""
    out = {}
    for o in observations:
        if o.get('value') in (None, '.'):
            continue
        d = o['date']
        if d not in out or o['realtime_start'] < out[d]['realtime_start']:
            out[d] = dict(date=d, realtime_start=o['realtime_start'], value=float(o['value']))
    return [out[d] for d in sorted(out)]


def fetch_vintages(series_id, start='2015-01-01', get=None):
    """First releases via ALFRED output_type=4 (chunked when a series has too many vintages) vs today's values."""
    key = env_value('FRED_API_KEY')
    if not key:
        return dict(status())
    from fx_scorecards import _get
    from signal_history import AlfredAuthError, fetch_first_release
    get = get or _get
    try:
        first = fetch_first_release(series_id, start, get=get)
        q = dict(series_id=series_id, api_key=key, file_type='json', observation_start=start)
        raw = json.loads(get(ALFRED_OBS_URL + '?' + urlencode(q)))      # no real-time window = current vintage
    except AlfredAuthError as e:
        return dict(status(), error=str(e))
    except Exception:  # noqa: BLE001 - the URL carries the key
        return dict(status(), error=f'ALFRED download failed for {series_id}.')
    latest = {o['date']: float(o['value']) for o in raw.get('observations', []) if o.get('value') not in (None, '.')}
    rows = [dict(date=r['date'], realtime_start=r.get('released'), value=r['value'], latest=latest.get(r['date'])) for r in first]
    revisions = [abs(r['latest'] - r['value']) for r in rows if r['latest'] is not None]
    return dict(status(), series=series_id, rows=rows[-36:], meanAbsRevision=round(sum(revisions) / len(revisions), 4) if revisions else None)


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    print(json.dumps(fetch_vintages(args[0], *(args[1:2])) if args else status()))
