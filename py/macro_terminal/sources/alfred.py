"""ALFRED real-time vintages for an honest (no look-ahead) backtest.

Needs a free FRED API key as FRED_API_KEY (optional extras: FRED_API_KEY2 / FRED_API_KEY_2).
Without a key the payload says so and nothing is fetched. With it, 'alfred.py <series> [start]'
returns, for each month, the value that was first published (the vintage available at the time)
next to today's revised value.
"""
from datetime import date
import json
import sys

from config import ALFRED_KEY_URL, ALFRED_OBS_URL
from fred_keys import fred_get, has_fred_key


ALFRED_CHUNK_YEARS = 4    # ALFRED caps vintage dates per request (~2000); daily series need chunked real-time windows


class AlfredAuthError(ValueError):
    pass


def _http_body(error):
    try:
        return error.read(2000).decode('utf-8', 'ignore')
    except Exception:  # noqa: BLE001
        return ''


def _alfred_obs(params, get):
    from urllib.error import HTTPError
    from config import ALFRED_OBS_URL
    from fx_scorecards import _get
    try:
        raw = json.loads(fred_get(ALFRED_OBS_URL, dict(params, file_type='json', output_type=4), get=get or _get))
    except ValueError as e:
        if 'FRED_API_KEY not set' in str(e):
            raise AlfredAuthError('ALFRED rejected the FRED_API_KEY (check the key in API keys).') from None
        raise
    except HTTPError as e:
        body = _http_body(e)
        if 'api_key' in body or e.code in (401, 403):
            raise AlfredAuthError('ALFRED rejected the FRED_API_KEY (check the key in API keys).') from None
        raise ValueError(f"ALFRED HTTP {e.code} for {params['series_id']}" + (' (too many vintages)' if 'vintage dates' in body else '') + '.') from None
    except Exception as e:  # noqa: BLE001 - the URL carries the key, so report the type only
        raise ValueError(f"ALFRED download failed for {params['series_id']} ({type(e).__name__}).") from None
    return [dict(date=o['date'], value=float(o['value']), released=o.get('realtime_start')) for o in raw.get('observations', []) if o.get('value') not in (None, '.')]


def fetch_as_of(series_id, as_of, start=None, get=None):
    """Observations as they stood on as_of (YYYY-MM-DD). Never exposes the key."""
    from urllib.error import HTTPError
    from config import ALFRED_OBS_URL
    from fx_scorecards import _get
    start = start or f'{int(as_of[:4]) - 3}-01-01'
    try:
        raw = json.loads(fred_get(ALFRED_OBS_URL, dict(
            series_id=series_id, file_type='json', realtime_start=as_of, realtime_end=as_of,
            observation_start=start, sort_order='asc',
        ), get=get or _get))
    except ValueError as e:
        if 'FRED_API_KEY not set' in str(e):
            raise AlfredAuthError('ALFRED rejected the FRED_API_KEY (check the key in API keys).') from None
        raise
    except HTTPError as e:
        body = _http_body(e)
        if 'api_key' in body or e.code in (401, 403):
            raise AlfredAuthError('ALFRED rejected the FRED_API_KEY (check the key in API keys).') from None
        raise ValueError(f"ALFRED HTTP {e.code} for {series_id}.") from None
    except Exception as e:  # noqa: BLE001 - the URL carries the key, so report the type only
        raise ValueError(f"ALFRED download failed for {series_id} ({type(e).__name__}).") from None
    rows = []
    for item in raw.get('observations') or []:
        if item.get('value') in (None, '', '.'):
            continue
        rows.append(dict(date=item['date'], value=float(item['value']), released=item.get('realtime_start') or as_of))
    return rows


def fetch_first_release(series_id, start='2003-01-01', get=None, today=None):
    """ALFRED initial-release values only (output_type=4), full history. Returns [{date, value}]; never exposes the key.
    Falls back to chunked windows (observations and real-time both inside the chunk) when one request has too many vintages."""
    try:
        return _alfred_obs(dict(series_id=series_id, observation_start=start, realtime_start='1776-07-04', realtime_end='9999-12-31'), get)
    except AlfredAuthError:
        raise                                   # never hide a bad key behind the chunked fallback
    except ValueError:
        pass
    today = today or date.today()
    out, y = [], int(start[:4])
    while y <= today.year:
        hi = min(y + ALFRED_CHUNK_YEARS, today.year + 1)
        obs_end = f'{hi - 1}-12-31'
        rt_end = date(hi, 3, 31)                               # first releases of late-December obs land in the next year
        # A window reaching the present must use FRED's open end: FRED rejects any dated realtime_end after its own US
        # date, and a local date east of the US is a day ahead for half of every day.
        rt_end = '9999-12-31' if rt_end >= today else rt_end.isoformat()
        out += _alfred_obs(dict(series_id=series_id, observation_start=f'{y}-01-01', observation_end=obs_end,
                                realtime_start=f'{y}-01-01', realtime_end=rt_end), get)
        y = hi
    return out


def status():
    has = has_fred_key()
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
    if not has_fred_key():
        return dict(status())
    from fx_scorecards import _get
    get = get or _get
    try:
        first = fetch_first_release(series_id, start, get=get)
        raw = json.loads(fred_get(ALFRED_OBS_URL, dict(series_id=series_id, file_type='json', observation_start=start), get=get))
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
