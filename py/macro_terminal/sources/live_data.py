"""Download published observations. Gemini never supplies the observed data."""
from log_util import warn
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from urllib.request import Request
from http_util import open_url
from urllib.error import HTTPError, URLError
import copy
import csv
import hashlib
import io
import json
import math

from build_dashboard import OUT, ROOT as ROOT, build_archive, render
from config import ALFRED_OBS_URL, FRED_CSV_URL, FRED_SERIES_URL, TIMEOUT_FRED, UA_FRED_CSV
from dates import shift_ym
from env_util import env_value

FRED = {
    'sentiment': ('UMCSENT', 'level'), 'permits': ('PERMIT', 'level'),
    'gdp': ('A191RL1Q225SBEA', 'level'), 'cpi': ('CPIAUCSL', 'yoy'),
    'core_cpi': ('CPILFESL', 'yoy'), 'ppi': ('WPSFD49207', 'yoy'),
    'core_ppi': ('WPSFD4131', 'yoy'), 'payrolls': ('PAYEMS', 'millions'),
    'jobs': ('PAYEMS', 'change'), 'm2': ('M2SL', 'yoy'),
    'fedfunds': ('FEDFUNDS', 'level'), 'treasury': ('GS10', 'level'),
    'fedassets': ('WALCL', 'trillions'), 'tips': ('DFII10', 'level'),
    'usd': ('TWEXBGSMTH', 'level'),
}

# FRED-only series not present in the Excel archive workbook.
SUPPLEMENTAL = {
    'tips': dict(
        id='tips', group='Monetary conditions', name='10-year TIPS real yield',
        sheet='DFII10', transform='level', unit='%', decimals=2,
        url='https://fred.stlouisfed.org/series/DFII10',
        note='Market yield on 10-year Treasury inflation-indexed securities (TIPS). Monthly points use the last published daily reading in each completed calendar month. Lower real yields reduce the opportunity cost of holding gold.',
        points=[], step=1, skipped=0, gaps=[],
    ),
    'usd': dict(
        id='usd', group='Monetary conditions', name='Broad USD index',
        sheet='TWEXBGSMTH', transform='level', unit='index', decimals=2,
        url='https://fred.stlouisfed.org/series/TWEXBGSMTH',
        note='Trade-weighted broad US dollar index (goods), monthly. A firmer dollar typically pressures gold priced in USD; a softer dollar supports it.',
        points=[], step=1, skipped=0, gaps=[],
    ),
}

def shift_month(d, n):
    date.fromisoformat(d)  # validate as before
    return shift_ym(d, n) + '-01'

def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def atomic_json(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False))
    tmp.replace(path)

def fingerprint(data):
    # Include provenance and full input histories: revisions invalidate an old forecast.
    content = [{k:s.get(k) for k in ('id','points','provider','seriesId','status')} for s in data['series']]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()

def parse_fred(text, series_id, today=None):
    today = today or date.today()
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or series_id not in reader.fieldnames or 'observation_date' not in reader.fieldnames:
        raise ValueError(f'{series_id}: unexpected download columns')
    rows = []
    seen = set()
    for row in reader:
        d = row['observation_date']
        dt = date.fromisoformat(d)
        if dt > today or row[series_id] in ('', '.'):
            continue
        value = float(row[series_id])
        if not math.isfinite(value):
            raise ValueError(f'{series_id}: non-finite observation')
        if d in seen:
            raise ValueError(f'{series_id}: duplicate observation date')
        seen.add(d)
        rows.append((d, value))
    if len(rows) < 12:
        raise ValueError(f'{series_id}: insufficient published history')
    rows.sort()
    return rows

def fetch_fred_api(series_id):
    """Official FRED JSON API — preferred when FRED_API_KEY is set (CSV graph endpoint is flaky)."""
    from urllib.parse import urlencode
    key = (env_value('FRED_API_KEY') or '').strip()
    if not key:
        raise ValueError('FRED_API_KEY not set')
    query = urlencode({
        'series_id': series_id,
        'api_key': key,
        'file_type': 'json',
        'observation_start': '1900-01-01',
        'sort_order': 'asc',
    })
    request = Request(f'{ALFRED_OBS_URL}?{query}', headers={'User-Agent': UA_FRED_CSV, 'Accept': 'application/json'})
    with open_url(request, timeout=TIMEOUT_FRED) as response:
        payload = json.loads(response.read(5_000_001).decode('utf-8'))
    today = date.today()
    rows, seen = [], set()
    for item in payload.get('observations') or []:
        d = item.get('date') or ''
        raw = item.get('value')
        if not d or raw in (None, '', '.'):
            continue
        dt = date.fromisoformat(d)
        if dt > today:
            continue
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(f'{series_id}: non-finite observation')
        if d in seen:
            raise ValueError(f'{series_id}: duplicate observation date')
        seen.add(d)
        rows.append((d, value))
    if len(rows) < 12:
        raise ValueError(f'{series_id}: insufficient published history')
    rows.sort()
    return dict(rows=rows, url=FRED_SERIES_URL.format(series_id), retrievedAt=stamp())


def fetch_fred_csv(series_id):
    url = FRED_CSV_URL.format(series_id)
    request = Request(url, headers={'User-Agent': UA_FRED_CSV})
    with open_url(request, timeout=TIMEOUT_FRED) as response:
        text = response.read(5_000_001).decode('utf-8-sig')
    if len(text) > 5_000_000:
        raise ValueError('Source response too large')
    rows = parse_fred(text, series_id)
    return dict(rows=rows, url=url, retrievedAt=stamp())


def fetch_fred(series_id):
    # Prefer the official API: the public CSV graph URL often fails from Cloud Run / HTTP2.
    try:
        return fetch_fred_api(series_id)
    except ValueError as api_error:
        if 'FRED_API_KEY not set' not in str(api_error):
            # API key present but series/payload failed — still try CSV before giving up.
            pass
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError, KeyError, TypeError):
        pass
    try:
        return fetch_fred_csv(series_id)
    except HTTPError as e:
        raise ValueError(f'FRED {series_id}: HTTP {e.code}') from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise ValueError(f'FRED {series_id}: download unavailable; retry refresh') from None

def transformed(old, source, series_id, transform):
    s = copy.deepcopy(old)
    rows = source['rows']
    original_dates = {}
    if s['id'] == 'fedassets':
        # Last weekly reading in each completed calendar month, no partial-month value.
        months = {}
        for d, v in rows:
            if d[:7] < date.today().isoformat()[:7]:
                months[d[:7]+'-01'] = (d, v)
        original_dates = {d:original for d,(original,v) in months.items()}
        rows = [(d,v) for d,(original,v) in months.items()]
    if s['id'] == 'tips':
        # DFII10 is daily; keep the last reading in each completed calendar month.
        months = {}
        for d, v in rows:
            if d[:7] < date.today().isoformat()[:7]:
                months[d[:7]+'-01'] = (d, v)
        original_dates = {d:original for d,(original,v) in months.items()}
        rows = [(d,v) for d,(original,v) in months.items()]
    lookup = dict(rows)
    points = []
    for d, v in rows:
        prior_date = None
        if transform in ('yoy','change'):
            prior_date = shift_month(d, -12 if transform == 'yoy' else -1)
            prior = lookup.get(prior_date)
            if prior is None or (transform == 'yoy' and prior == 0):
                continue
            value = (v/prior-1)*100 if transform == 'yoy' else v-prior
        else:
            value = v * {'level':1, 'millions':.001, 'trillions':.000001}[transform]
        points.append([d, round(value,9), series_id, v, prior_date])
    if not points:
        raise ValueError(f'{series_id}: no usable transformed values')
    step = 3 if s['id']=='gdp' else 1
    s.update(points=points, transform=transform, step=step, skipped=0,
             gaps=[b[0] for a,b in zip(points,points[1:]) if shift_month(a[0],step)!=b[0]],
             rawStart=rows[0][0], rawEnd=rows[-1][0], provider='FRED', seriesId=series_id,
             retrievedAt=source['retrievedAt'], status='downloaded', sheet=series_id,
             sourceObservationDate=original_dates.get(points[-1][0], points[-1][0]),
             url=f'https://fred.stlouisfed.org/series/{series_id}', downloadUrl=source['url'],
             frequency='Quarterly' if step==3 else 'Monthly')
    notes = {
        'gdp':'Real GDP growth, percent change from preceding quarter at a seasonally adjusted annual rate. FRED reference-quarter dates replace the ambiguous workbook date labels.',
        'fedassets':'Last published weekly Federal Reserve total-assets reading in each completed calendar month, converted from millions to trillions of dollars. The current incomplete month is excluded. This replaces the workbook’s quarterly sampling.',
        'treasury':'Monthly average 10-year Treasury constant-maturity yield, in percent, from GS10. This replaces the workbook’s undocumented aggregation of weekly data.',
        'sentiment':'University of Michigan consumer sentiment index as available through FRED. Provider publication lag can differ from the latest survey release.',
        'tips':'Market yield on 10-year Treasury inflation-indexed securities (TIPS / DFII10). Monthly points use the last published daily reading in each completed calendar month. Lower real yields reduce gold’s opportunity cost.',
        'usd':'Trade-weighted broad US dollar index (goods) from TWEXBGSMTH. Used with TIPS real yields for the monthly XAU/USD macro bias.',
    }
    s['note'] = notes.get(s['id'],s['note'].replace('supplied ','').replace('workbook Sources tab','source-series mapping').replace('from column B, ','').replace('Source levels','Underlying levels'))
    return s

def refresh(progress=None):
    def report(done, total, detail=''):
        if callable(progress):
            try:
                progress(done, total, detail)
            except Exception:
                pass

    archive = build_archive()
    try:
        from database import get_macro_snapshot, save_macro_snapshot
        save_macro_snapshot('archive', archive)
        prior = get_macro_snapshot('current') or (json.loads((OUT/'current.json').read_text()) if (OUT/'current.json').exists() else archive)
    except Exception:
        prior = json.loads((OUT/'current.json').read_text()) if (OUT/'current.json').exists() else archive
    old = {s['id']:s for s in prior['series']}
    archive_by_id = {s['id']:s for s in archive['series']}
    downloads, errors = {}, {}
    with ThreadPoolExecutor(max_workers=12) as executor:
        from market_context import MARKET_SERIES
        wanted = dict.fromkeys([x[0] for x in FRED.values()] + [x[0] for x in MARKET_SERIES.values()])
        total = len(wanted)
        report(0, total, 'Starting FRED downloads')
        tasks = {executor.submit(fetch_fred, sid):sid for sid in wanted}
        done = 0
        for future in as_completed(tasks):
            sid = tasks[future]
            try:
                downloads[sid] = future.result()
            except Exception as e:
                errors[sid] = str(e) if isinstance(e,ValueError) else f'{sid}: download or parsing failed'
            done += 1
            report(done, total, sid)
    result=[]
    for item in archive['series']:
        sid=item['id']
        if sid not in FRED:
            continue
        fred_id, transform = FRED[sid]
        if fred_id in downloads:
            try:
                s=transformed(item, downloads[fred_id], fred_id, transform)
            except Exception:
                errors[fred_id]=f'{fred_id}: invalid transformed series; kept previous data'
                s=copy.deepcopy(old[sid]);s.update(status='refresh_failed',refreshError=errors[fred_id])
        else:
            s=copy.deepcopy(old[sid]);s.update(status='refresh_failed',refreshError=errors[fred_id])
        result.append(s)
    for sid, template in SUPPLEMENTAL.items():
        fred_id, transform = FRED[sid]
        base = copy.deepcopy(old.get(sid) or template)
        base.update(template)
        if fred_id in downloads:
            try:
                s = transformed(base, downloads[fred_id], fred_id, transform)
            except Exception:
                errors[fred_id] = f'{fred_id}: invalid transformed series; kept previous data'
                s = copy.deepcopy(base)
                if not s.get('points'):
                    continue
                s.update(status='refresh_failed', refreshError=errors[fred_id])
        else:
            s = copy.deepcopy(base)
            if not s.get('points'):
                continue
            s.update(status='refresh_failed', refreshError=errors.get(fred_id, f'{fred_id}: download unavailable'))
        result.append(s)
    from ism import refresh_series
    for sid in ('ism', 'services'):
        item = refresh_series(sid)
        s=copy.deepcopy(archive_by_id[sid])
        values = item['values']
        live = bool(item.get('live'))
        s.update(points=[[d,v,'ISM report',v,None] for d,v in values],
                 provider='ISM',seriesId=sid.upper(),
                 status='live' if live else 'manual_snapshot',
                 retrievedAt=item.get('retrievedAt'),url=item['url'],rawStart=values[0][0],
                 rawEnd=values[-1][0],skipped=0,gaps=[],frequency='Monthly',
                 note=('Official ISM headline PMI from the latest report’s 12-month history. '
                       'Percentiles describe this short window. Use the archive for older workbook data.'
                       if live else
                       'Official ISM headline PMI from the last verified 12-month snapshot. '
                       'The live report download was unavailable, so the previous official print was kept.'))
        result.append(s)
    from market_context import MARKET_SERIES, build_market_context, release_status
    for s in result:
        s['release'] = release_status(s)
    market_ids = {x[0] for x in MARKET_SERIES.values()} - {x[0] for x in FRED.values()}
    market_errors = {k: errors.pop(k) for k in list(errors) if k in market_ids}
    market = build_market_context(downloads, market_errors)
    order={s['id']:i for i,s in enumerate(archive['series'])}
    # Supplemental FRED series (e.g. TIPS) sit after workbook archive indicators.
    result.sort(key=lambda s: order.get(s['id'], len(order) + list(SUPPLEMENTAL).index(s['id']) if s['id'] in SUPPLEMENTAL else 999))
    payload=dict(source='FRED downloads and official ISM reports', mode='current', built=stamp(),
                 refreshedAt=stamp(), errors=errors, series=result, marketContext=market,
                 marketContextErrors=market_errors,
                 latest=max(s['points'][-1][0] for s in result), earliest=min(s['points'][0][0] for s in result))
    payload['fingerprint']=fingerprint(payload)
    try:
        from database import save_macro_snapshot, checkpoint_db
        save_macro_snapshot('current', payload)
        checkpoint_db()
    except Exception as error:
        warn('live_data', error)
    try:
        render(payload)
    except OSError as error:
        warn('live_data', error)
    return payload

if __name__=='__main__':
    data=refresh()
    try:
        from alfred import fetch_first_release, status
        from feed_cache import cached_or_fetch
        from vintages import attach
        def _rows(series_id):
            if not status()['available']:
                return None
            rows = cached_or_fetch(f'alfred-first-v3-{series_id}', lambda: fetch_first_release(series_id), 24)
            return rows if isinstance(rows, list) and rows else None
        attach(data, fetch=True, loader=_rows)
        try:
            from database import save_macro_snapshot, checkpoint_db
            save_macro_snapshot('current', data)
            checkpoint_db()
        except Exception as error:
            warn('vintages persist', error)
        render(data)
    except Exception as error:
        warn('vintages', error)
    for s in data['series']:
        print(s['id'],s['points'][-1][:2],s['status'])
    print('Refresh errors:',data['errors'])
