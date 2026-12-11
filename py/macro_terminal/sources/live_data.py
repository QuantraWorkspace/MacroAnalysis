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

from build_dashboard import ROOT, OUT, build_archive, render
from config import FRED_CSV_URL, TIMEOUT_FRED, UA_FRED_CSV
from dates import shift_ym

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

def fetch_fred(series_id):
    url = FRED_CSV_URL.format(series_id)
    request = Request(url, headers={'User-Agent': UA_FRED_CSV})
    try:
        with open_url(request, timeout=TIMEOUT_FRED) as response:
            text = response.read(5_000_001).decode('utf-8-sig')
        if len(text) > 5_000_000:
            raise ValueError('Source response too large')
        rows = parse_fred(text, series_id)
        return dict(rows=rows, url=url, retrievedAt=stamp())
    except HTTPError as e:
        raise ValueError(f'FRED {series_id}: HTTP {e.code}') from None
    except (URLError, TimeoutError):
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

def refresh():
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
    with ThreadPoolExecutor(max_workers=4) as executor:
        from market_context import MARKET_SERIES
        wanted = dict.fromkeys([x[0] for x in FRED.values()] + [x[0] for x in MARKET_SERIES.values()])
        tasks = {executor.submit(fetch_fred, sid):sid for sid in wanted}
        for future in as_completed(tasks):
            sid = tasks[future]
            try:
                downloads[sid] = future.result()
            except Exception as e:
                errors[sid] = str(e) if isinstance(e,ValueError) else f'{sid}: download or parsing failed'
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
    verified=json.loads((ROOT/'data/ism_verified.json').read_text())
    for sid, item in verified['series'].items():
        s=copy.deepcopy(archive_by_id[sid])
        # Keep the manually verified history separate from the incomplete old workbook.
        s.update(points=[[d,v,'ISM report',v,None] for d,v in item['values']],
                 provider='ISM',seriesId=sid.upper(),status='manual_snapshot',
                 retrievedAt=verified['verified_on'],url=item['url'],rawStart=item['values'][0][0],
                 rawEnd=item['values'][-1][0],skipped=0,gaps=[],frequency='Monthly',
                 note='Official ISM headline PMI, manually verified from the August 2026 report. Only the report’s 12-month history is included here. Percentiles describe this short window. Use the archive for older workbook data. This series needs manual updates; Refresh does not download it.')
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
    payload=dict(source='FRED downloads and verified ISM reports', mode='current', built=stamp(),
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
    for s in data['series']:
        print(s['id'],s['points'][-1][:2],s['status'])
    print('Refresh errors:',data['errors'])
