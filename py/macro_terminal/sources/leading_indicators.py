"""Leading indicators for one US release, fetched before the model estimates it.

Each release type maps to a few FRED series published ahead of it that move with it: ADP and weekly
claims before payrolls, petrol and crude prices before CPI, CPI before PCE, GDPNow before GDP, the
regional Fed surveys before the national manufacturing data. The model receives these readings with
their series IDs and dates, so its component build-up rests on figures it was actually given rather
than on recall. Keyless FRED graph CSV, cached per series. A series that cannot be downloaded is
reported as unavailable; it never blocks the estimate.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import re

from config import CALENDAR_DIR, FRED_CSV_URL, TIMEOUT_FRED, UA_FRED_CSV
from http_util import http_get
from live_data import atomic_json, parse_fred

CACHE = CALENDAR_DIR / 'leading'
TTL = timedelta(hours=6)
HISTORY_DAYS = 4 * 366     # quarterly series need 12+ points for the FRED parser
SHOWN = 6                  # readings per series given to the model

# id: (label, change, monthly)
#   change  - 'pct': % change from the prior reading; 'diff': difference from the prior reading
#   monthly - True for weekly or daily series: averaged by calendar month first (the latest month may be partial)
SERIES = {
    'ADPMNUSNERSA': ('ADP private payrolls (thousands)', 'diff', False),
    'PAYEMS': ('Nonfarm payrolls (thousands)', 'diff', False),
    'UNRATE': ('Unemployment rate (%)', 'diff', False),
    'CES0500000003': ('Average hourly earnings, private ($)', 'pct', False),
    'ICSA': ('Initial jobless claims, weekly', 'diff', False),
    'IC4WSA': ('Initial claims, 4-week average', 'diff', False),
    'CCSA': ('Continuing claims, weekly', 'diff', False),
    'CPIAUCSL': ('CPI, all items (index)', 'pct', False),
    'CPILFESL': ('CPI less food and energy (index)', 'pct', False),
    'PCEPI': ('PCE price index', 'pct', False),
    'PCEPILFE': ('PCE price index less food and energy', 'pct', False),
    'WPSFD49207': ('PPI, final demand (index)', 'pct', False),
    'WPSFD4131': ('PPI, final demand less foods and energy (index)', 'pct', False),
    'GASREGW': ('Regular petrol, US average ($/gallon), monthly average', 'pct', True),
    'DCOILWTICO': ('WTI crude ($/barrel), monthly average', 'pct', True),
    'RSAFS': ('Retail and food services sales ($M)', 'pct', False),
    'RSFSXMV': ('Retail sales excluding motor vehicles ($M)', 'pct', False),
    'TOTALSA': ('Light vehicle sales (millions, annual rate)', 'pct', False),
    'GDPNOW': ('Atlanta Fed GDPNow, real GDP q/q annualised (%)', 'diff', False),
    'A191RL1Q225SBEA': ('Real GDP q/q annualised (%)', 'diff', False),
    'GACDINA066MNFRBNY': ('Empire State manufacturing, general conditions', 'diff', False),
    'GACDFSA066MSFRBPHI': ('Philadelphia Fed manufacturing, general activity', 'diff', False),
    'INDPRO': ('Industrial production (index)', 'pct', False),
    'TCU': ('Capacity utilisation (%)', 'diff', False),
    'UMCSENT': ('University of Michigan consumer sentiment', 'diff', False),
    'DFF': ('Effective federal funds rate (%), monthly average', 'diff', True),
    'DGS2': ('2-year Treasury yield (%), monthly average', 'diff', True),
    'DTB3': ('3-month Treasury bill (%), monthly average', 'diff', True),
}

# First match wins: CPI before PCE, so 'Core PCE' never matches the CPI pattern and vice versa.
KINDS = [
    ('claims', r'unemployment claims|jobless claims', ['ICSA', 'IC4WSA', 'CCSA']),
    ('payrolls', r'non-?farm|unemployment rate|average hourly earnings|participation rate|adp',
     ['ADPMNUSNERSA', 'ICSA', 'CCSA', 'PAYEMS', 'UNRATE', 'CES0500000003']),
    ('cpi', r'\bcpi\b', ['CPIAUCSL', 'CPILFESL', 'GASREGW', 'DCOILWTICO']),
    ('ppi', r'\bppi\b', ['WPSFD49207', 'WPSFD4131', 'DCOILWTICO']),
    ('pce', r'\bpce\b', ['PCEPI', 'PCEPILFE', 'CPIAUCSL', 'CPILFESL']),
    ('retail', r'retail sales', ['RSAFS', 'RSFSXMV', 'TOTALSA', 'GASREGW']),
    ('gdp', r'\bgdp\b', ['GDPNOW', 'A191RL1Q225SBEA']),
    ('manufacturing', r'ism manufacturing|manufacturing pmi|empire state|philly fed|philadelphia fed|industrial production|capacity utili[sz]ation|chicago pmi',
     ['GACDINA066MNFRBNY', 'GACDFSA066MSFRBPHI', 'INDPRO', 'TCU']),
    ('sentiment', r'consumer sentiment|inflation expectations', ['UMCSENT', 'GASREGW']),
    ('fed', r'federal funds rate|fomc', ['DFF', 'DGS2', 'DTB3']),
]


def kind_of(title):
    t = (title or '').lower()
    return next(((kind, ids) for kind, pattern, ids in KINDS if re.search(pattern, t)), (None, []))


def monthly_average(rows):
    months = {}
    for d, v in rows:
        months.setdefault(d[:7], []).append(v)
    return [(f'{m}-01', sum(vs) / len(vs)) for m, vs in sorted(months.items())]


def readings(rows, change, monthly, cutoff):
    """The last SHOWN readings dated on or before the cutoff, each with its change from the prior reading."""
    rows = [(d, v) for d, v in rows if d <= cutoff]
    if monthly:
        rows = monthly_average(rows)
    out = []
    for (_, prior), (d, v) in zip(rows, rows[1:]):
        delta = (v / prior - 1) * 100 if change == 'pct' and prior else v - prior
        out.append([d, round(v, 4), round(delta, 4)])
    return out[-SHOWN:]


def download(series_id, today):
    start = (today - timedelta(days=HISTORY_DAYS)).isoformat()
    url = f'{FRED_CSV_URL.format(series_id)}&cosd={start}'
    text = http_get(url, timeout=TIMEOUT_FRED, limit=2_000_000, headers={'User-Agent': UA_FRED_CSV, 'Accept': 'text/csv'})
    return parse_fred(text, series_id, today)


def cached_rows(series_id, now, fetch=download):
    """Rows for one series: fresh cache, else a download, else the last saved copy marked stale."""
    path = CACHE / f'{series_id}.json'
    saved = None
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    if saved and now - datetime.fromisoformat(saved['fetchedAt']) < TTL:
        return saved['rows'], saved['fetchedAt'], False
    try:
        rows = [list(r) for r in fetch(series_id, now.date())]
    except Exception:
        if saved:
            return saved['rows'], saved['fetchedAt'], True
        raise
    CACHE.mkdir(parents=True, exist_ok=True)
    stamp = now.isoformat(timespec='seconds')
    atomic_json(path, {'seriesId': series_id, 'fetchedAt': stamp, 'rows': rows})
    return rows, stamp, False


def for_event(event, now=None, fetch=download):
    """Leading indicators for this release, as the model will see them. Never raises."""
    now = now or datetime.now(timezone.utc)
    kind, ids = kind_of(event.get('title'))
    if not kind:
        return {'kind': None, 'series': [], 'note': 'No free leading indicators are mapped to this release.'}
    cutoff = (event.get('date') or now.isoformat())[:10]

    def one(series_id):
        label, change, monthly = SERIES[series_id]
        entry = {'id': series_id, 'label': label, 'url': f'https://fred.stlouisfed.org/series/{series_id}',
                 'change': '% change from prior' if change == 'pct' else 'change from prior'}
        try:
            rows, fetched, stale = cached_rows(series_id, now, fetch)
        except Exception:
            return {**entry, 'available': False}
        shown = readings(rows, change, monthly, cutoff)
        if not shown:
            return {**entry, 'available': False}
        return {**entry, 'available': True, 'columns': ['date', 'value', 'change'], 'readings': shown,
                'retrievedAt': fetched, **({'stale': True} if stale else {})}

    with ThreadPoolExecutor(max_workers=len(ids)) as pool:
        series = list(pool.map(one, ids))
    return {'kind': kind, 'source': 'FRED (St. Louis Fed)', 'cutoff': cutoff, 'series': series,
            'used': [s['id'] for s in series if s['available']]}


if __name__ == '__main__':
    import sys
    print(json.dumps(for_event({'title': ' '.join(sys.argv[1:]) or 'Non-Farm Employment Change',
                                'date': date.today().isoformat()}), indent=2))
