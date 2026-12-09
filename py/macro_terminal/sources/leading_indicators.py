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
import html
import json
import math
import re

from config import CALENDAR_DIR, FRED_CSV_URL, ROOT, TIMEOUT_FRED, UA_FRED_CSV
from dates import shift_ym
import fed
from http_util import http_get
from live_data import atomic_json, parse_fred
from series_registry import BREAKEVEN_10Y

CACHE = CALENDAR_DIR / 'leading'
TTL = timedelta(hours=6)
HISTORY_DAYS = 4 * 366     # quarterly series need 12+ points for the FRED parser
SHOWN = 6                  # readings per series given to the model
SHOWN_WEEKLY = 12          # weekly claims history length
CLEVELAND_NOWCAST_URL = 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting'

_MONTH_NAMES = {
    'jan': 1, 'january': 1, 'feb': 2, 'february': 2, 'mar': 3, 'march': 3,
    'apr': 4, 'april': 4, 'may': 5, 'jun': 6, 'june': 6,
    'jul': 7, 'july': 7, 'aug': 8, 'august': 8, 'sep': 9, 'sept': 9, 'september': 9,
    'oct': 10, 'october': 10, 'nov': 11, 'november': 11, 'dec': 12, 'december': 12,
}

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
    'JTSJOL': ('JOLTS job openings, total nonfarm (thousands)', 'diff', False),
    'JTSQUR': ('JOLTS quits rate, total nonfarm (%)', 'diff', False),
    'IHLIDXUS': ('Indeed job postings index (US), monthly average', 'pct', True),
    'PCE': ('Personal consumption expenditures ($B SAAR)', 'pct', False),
    'PI': ('Personal income ($B SAAR)', 'pct', False),
    'ECIALLCIV': ('Employment Cost Index, total compensation, civilian (index)', 'pct', False),
    'DGORDER': ('Durable goods new orders ($M)', 'pct', False),
    'GDPDEF': ('GDP implicit price deflator (index)', 'pct', False),
    'PPCDINA066MNFRBNY': ('Empire State manufacturing, prices paid', 'diff', False),
    'PPCDFSA066MSFRBPHI': ('Philly Fed manufacturing, prices paid', 'diff', False),
    'MICH': ('University of Michigan 1-year inflation expectations (%)', 'diff', False),
    'T5YIE': ('5-year breakeven inflation rate (%)', 'diff', True),
    BREAKEVEN_10Y: ('10-year breakeven inflation rate (%)', 'diff', True),
    'CUSR0000SAH1': ('CPI shelter (index)', 'pct', False),
    'CUSR0000SETA02': ('CPI used cars and trucks (index)', 'pct', False),
    'CPIUFDSL': ('CPI food (index)', 'pct', False),
    'SRVPRD': ('Service-providing employees (thousands)', 'diff', False),
    'DFEDTARU': ('FOMC target range upper limit (%)', 'diff', False),
    'DFEDTARL': ('FOMC target range lower limit (%)', 'diff', False),
    'FEDTARMD': ('FOMC SEP median fed funds rate projection (%)', 'diff', False),
}

SEASONAL_ADJUSTMENT = {
    'ADPMNUSNERSA': 'NSA',
    'PAYEMS': 'SA',
    'UNRATE': 'SA',
    'CES0500000003': 'SA',
    'ICSA': 'SA',
    'IC4WSA': 'SA',
    'CCSA': 'SA',
    'CPIAUCSL': 'SA',
    'CPILFESL': 'SA',
    'PCEPI': 'SA',
    'PCEPILFE': 'SA',
    'WPSFD49207': 'SA',
    'WPSFD4131': 'SA',
    'GASREGW': 'NSA',
    'DCOILWTICO': 'NSA',
    'RSAFS': 'SA',
    'RSFSXMV': 'SA',
    'TOTALSA': 'SA',
    'GDPNOW': 'SA',
    'A191RL1Q225SBEA': 'SA',
    'GACDINA066MNFRBNY': 'SA',
    'GACDFSA066MSFRBPHI': 'SA',
    'INDPRO': 'SA',
    'TCU': 'SA',
    'UMCSENT': 'NSA',
    'DFF': 'NSA',
    'DGS2': 'NSA',
    'DTB3': 'NSA',
    'JTSJOL': 'SA',
    'JTSQUR': 'SA',
    'IHLIDXUS': 'SA',
    'PCE': 'SA',
    'PI': 'SA',
    'ECIALLCIV': 'SA',
    'DGORDER': 'SA',
    'GDPDEF': 'SA',
    'PPCDINA066MNFRBNY': 'SA',
    'PPCDFSA066MSFRBPHI': 'SA',
    'MICH': 'NSA',
    'T5YIE': 'NSA',
    BREAKEVEN_10Y: 'NSA',
    'CUSR0000SAH1': 'SA',
    'CUSR0000SETA02': 'SA',
    'CPIUFDSL': 'SA',
    'SRVPRD': 'SA',
    'DFEDTARU': 'NSA',
    'DFEDTARL': 'NSA',
    'FEDTARMD': 'NSA',
}

SERIES_CADENCE = {
    'ADPMNUSNERSA': 'monthly',
    'PAYEMS': 'monthly',
    'UNRATE': 'monthly',
    'CES0500000003': 'monthly',
    'ICSA': 'weekly',
    'IC4WSA': 'weekly',
    'CCSA': 'weekly',
    'CPIAUCSL': 'monthly',
    'CPILFESL': 'monthly',
    'PCEPI': 'monthly',
    'PCEPILFE': 'monthly',
    'WPSFD49207': 'monthly',
    'WPSFD4131': 'monthly',
    'GASREGW': 'weekly',
    'DCOILWTICO': 'daily',
    'RSAFS': 'monthly',
    'RSFSXMV': 'monthly',
    'TOTALSA': 'monthly',
    'GDPNOW': 'quarterly',
    'A191RL1Q225SBEA': 'quarterly',
    'GACDINA066MNFRBNY': 'monthly',
    'GACDFSA066MSFRBPHI': 'monthly',
    'INDPRO': 'monthly',
    'TCU': 'monthly',
    'UMCSENT': 'monthly',
    'DFF': 'daily',
    'DGS2': 'daily',
    'DTB3': 'daily',
    'JTSJOL': 'monthly',
    'JTSQUR': 'monthly',
    'IHLIDXUS': 'daily',
    'PCE': 'monthly',
    'PI': 'monthly',
    'ECIALLCIV': 'quarterly',
    'DGORDER': 'monthly',
    'GDPDEF': 'quarterly',
    'PPCDINA066MNFRBNY': 'monthly',
    'PPCDFSA066MSFRBPHI': 'monthly',
    'MICH': 'monthly',
    'T5YIE': 'daily',
    BREAKEVEN_10Y: 'daily',
    'CUSR0000SAH1': 'monthly',
    'CUSR0000SETA02': 'monthly',
    'CPIUFDSL': 'monthly',
    'SRVPRD': 'monthly',
    'DFEDTARU': 'daily',
    'DFEDTARL': 'daily',
    'FEDTARMD': 'quarterly',
}

# First match wins: specific sub-indices and price indicators precede broad headline patterns.
KINDS = [
    ('claims', r'unemployment claims|jobless claims|continuing claims', ['ICSA', 'IC4WSA', 'CCSA']),
    ('jolts', r'\bjolts\b|job openings', ['JTSJOL', 'JTSQUR', 'IHLIDXUS', 'ICSA', 'PAYEMS']),
    ('eci', r'employment cost index|\beci\b', ['ECIALLCIV', 'CES0500000003', 'PAYEMS', 'UNRATE']),
    ('payrolls', r'non-?farm|unemployment rate|average hourly earnings|participation rate|\badp\b',
     ['ADPMNUSNERSA', 'ICSA', 'CCSA', 'PAYEMS', 'UNRATE', 'CES0500000003']),
    ('gdp_price', r'gdp price index|gdp deflator', ['GDPDEF', 'PCEPI', 'CPIAUCSL']),
    ('gdp', r'\bgdp\b|gross domestic product', ['GDPNOW', 'A191RL1Q225SBEA', 'RSAFS', 'INDPRO']),
    ('ism_prices', r'(?:ism|manufacturing).*(?:prices|price index)|prices paid',
     ['PPCDINA066MNFRBNY', 'PPCDFSA066MSFRBPHI', 'DCOILWTICO', 'GASREGW', 'WPSFD49207']),
    ('services', r'ism services|services pmi|non-?manufacturing pmi|final services pmi',
     ['SRVPRD', 'RSAFS', 'PCE', 'ICSA', 'UMCSENT']),
    ('manufacturing', r'ism manufacturing|manufacturing pmi|empire state|philly fed|philadelphia fed|industrial production|capacity utili[sz]ation|chicago pmi',
     ['GACDINA066MNFRBNY', 'GACDFSA066MSFRBPHI', 'INDPRO', 'TCU', 'DGORDER']),
    ('factory_orders', r'factory orders|durable goods', ['DGORDER', 'INDPRO', 'GACDINA066MNFRBNY']),
    ('pce', r'\bpce\b', ['PCEPI', 'PCEPILFE', 'CPIAUCSL', 'CPILFESL', 'WPSFD49207', 'WPSFD4131']),
    ('cpi', r'\bcpi\b|consumer price', ['CPIAUCSL', 'CPILFESL', 'CUSR0000SAH1', 'CUSR0000SETA02', 'CPIUFDSL', 'GASREGW', 'DCOILWTICO']),
    ('ppi', r'\bppi\b|producer price', ['WPSFD49207', 'WPSFD4131', 'DCOILWTICO', 'GASREGW']),
    ('spending_income', r'personal spending|personal income', ['RSAFS', 'PAYEMS', 'CES0500000003', 'PCE', 'PI']),
    ('retail', r'retail sales', ['RSAFS', 'RSFSXMV', 'TOTALSA', 'GASREGW']),
    ('inflation_exp', r'inflation expectations', ['MICH', 'T5YIE', BREAKEVEN_10Y, 'GASREGW', 'UMCSENT']),
    ('sentiment', r'consumer sentiment|consumer confidence', ['UMCSENT', 'GASREGW', 'T5YIE']),
    ('fed', r'federal funds rate|fomc', ['DFEDTARU', 'DFEDTARL', 'DFF', 'DTB3', 'DGS2', 'FEDTARMD']),
]

_FED_CONTEXT_IDS = (
    'DFEDTARU', 'DFEDTARL', 'DFF', 'DTB3', 'DGS2', 'DGS1',
    'PCEPILFE', 'PCEPI', 'UNRATE', 'NROU', 'FEDTARMD', 'FEDTARMDLR', 'MICH',
)


def kind_of(title):
    t = (title or '').lower()
    return next(((kind, ids) for kind, pattern, ids in KINDS if re.search(pattern, t)), (None, []))


def infer_reference_period(title, event_date):
    """Infer the economic reference period for a release from its title and scheduled release date."""
    cutoff_date = (event_date.isoformat() if hasattr(event_date, 'isoformat') else str(event_date or date.today().isoformat()))[:10]
    event_month = cutoff_date[:7]
    kind, _ = kind_of(title)
    t = (title or '').lower()

    if kind == 'claims':
        return {'period': 'weekly', 'endMonth': event_month, 'isQuarterly': False, 'isWeekly': True}

    if kind in ('gdp', 'gdp_price', 'eci'):
        year = int(event_month[:4])
        mon = int(event_month[5:7])
        if mon <= 3:
            q_year, q_num, end_m = year - 1, 4, f'{year - 1}-12'
        elif mon <= 6:
            q_year, q_num, end_m = year, 1, f'{year}-03'
        elif mon <= 9:
            q_year, q_num, end_m = year, 2, f'{year}-06'
        else:
            q_year, q_num, end_m = year, 3, f'{year}-09'
        return {'period': f'{q_year}-Q{q_num}', 'endMonth': end_m, 'isQuarterly': True, 'isWeekly': False}

    if kind == 'fed' or re.search(
        r'\b(?:uom|michigan|consumer sentiment|inflation expectations|consumer confidence|chicago pmi|empire state|philly fed|philadelphia fed)\b',
        t,
    ):
        return {'period': event_month, 'endMonth': event_month, 'isQuarterly': False, 'isWeekly': False}

    if kind == 'jolts':
        day = int(cutoff_date[8:10]) if len(cutoff_date) >= 10 and cutoff_date[8:10].isdigit() else 1
        end_m = shift_ym(event_month, -2 if day <= 15 else -1)
        return {'period': end_m, 'endMonth': end_m, 'isQuarterly': False, 'isWeekly': False}

    end_m = shift_ym(event_month, -1)
    return {'period': end_m, 'endMonth': end_m, 'isQuarterly': False, 'isWeekly': False}


def monthly_average(rows):
    months = {}
    for d, v in rows:
        months.setdefault(d[:7], []).append(v)
    return [(f'{m}-01', sum(vs) / len(vs)) for m, vs in sorted(months.items())]


def readings(rows, change, monthly, cutoff, limit=SHOWN, ref_month=None):
    """The last `limit` readings dated on or before the cutoff, each with its change from the prior reading."""
    rows = [(d, v) for d, v in rows if d <= cutoff]
    if monthly:
        if ref_month:
            rows = [(d, v) for d, v in rows if d[:7] <= ref_month]
        rows = monthly_average(rows)
    out = []
    for (_, prior), (d, v) in zip(rows, rows[1:]):
        delta = (v / prior - 1) * 100 if change == 'pct' and prior else v - prior
        out.append([d, round(v, 4), round(delta, 4)])
    return out[-limit:]


def _find_ref_week(rows, ym):
    """Find the claims observation for the week containing the 12th of `ym` (fallback: closest in 10..18)."""
    target_12 = date.fromisoformat(f'{ym}-12')
    prefix = f'{ym}-'
    exact_band = []
    wide_band = []
    for d, v in rows:
        if not d.startswith(prefix):
            continue
        day = int(d[8:10])
        if 12 <= day <= 18:
            exact_band.append((d, v))
        if 10 <= day <= 18:
            wide_band.append((d, v))
    pool = exact_band or wide_band
    if not pool:
        return None
    return min(pool, key=lambda item: (abs((date.fromisoformat(item[0]) - target_12).days), date.fromisoformat(item[0]) < target_12))


def bls_reference_week_comparison(rows, ref_month):
    """Compare BLS 12th-of-month survey week claims against the prior month's reference week."""
    if not rows or not ref_month:
        return None
    ordered = sorted((str(d)[:10], float(v)) for d, v in rows if d and v is not None)
    prior_month = shift_ym(ref_month, -1)
    target = _find_ref_week(ordered, ref_month)
    prior = _find_ref_week(ordered, prior_month)
    if not target or not prior:
        return None

    def _avg4(end_date):
        window = [v for d, v in ordered if d <= end_date][-4:]
        return sum(window) / len(window) if len(window) == 4 else None

    delta = round(target[1] - prior[1], 4)
    pct = round((target[1] / prior[1] - 1) * 100, 4) if prior[1] else None
    t4 = _avg4(target[0])
    p4 = _avg4(prior[0])
    return {
        'refMonth': ref_month,
        'priorMonth': prior_month,
        'targetWeekDate': target[0],
        'targetValue': round(target[1], 4),
        'priorWeekDate': prior[0],
        'priorValue': round(prior[1], 4),
        'delta': delta,
        'pctChange': pct,
        'avg4wDelta': round(t4 - p4, 4) if (t4 is not None and p4 is not None) else None,
    }


def _yoy_context(series_id, change, base_rows):
    """Compute 12-month-ago value and YoY diff/pct from full series history up to cutoff."""
    if not base_rows:
        return {}
    latest_d, latest_v = base_rows[-1]
    cadence = SERIES_CADENCE.get(series_id, 'monthly')
    monthly = SERIES.get(series_id, ('', '', False))[2]
    match = None
    if cadence == 'weekly' and not monthly:
        target_dt = date.fromisoformat(latest_d) - timedelta(days=364)
        candidates = [
            (abs((date.fromisoformat(d) - target_dt).days), d, v)
            for d, v in base_rows
            if abs((date.fromisoformat(d) - target_dt).days) <= 10
        ]
        if candidates:
            _, d12, v12 = min(candidates)
            match = (d12, v12)
    else:
        target_ym = shift_ym(latest_d[:7], -12)
        candidates = [(d, v) for d, v in base_rows if d[:7] == target_ym]
        if candidates:
            match = candidates[-1]
    if not match:
        return {}
    d12, v12 = match
    out = {
        'date12mAgo': d12,
        'value12mAgo': round(v12, 4),
        'yoyDiff': round(latest_v - v12, 4),
    }
    if change == 'pct' and v12:
        out['yoyPct'] = round((latest_v / v12 - 1) * 100, 4)
    if series_id == 'ADPMNUSNERSA':
        out['yoyChange'] = out['yoyDiff']
        out['sameMonthPriorYear'] = [d12, round(v12, 4)]
    return out


def _norm_title(title):
    return re.sub(r'\s+', ' ', str(title or '').strip().lower())


def historicalActuals(title, history_path=None, limit=8, cutoff=None):
    """Past actual/previous releases for `title` from history.json, strictly omitting consensus."""
    path = history_path or (CALENDAR_DIR / 'history.json')
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    entries = list(raw.values()) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    want = _norm_title(title)
    if not want:
        return []
    out = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        if _norm_title(item.get('title')) != want:
            continue
        actual = str(item.get('actual') or '').strip()
        if not actual:
            continue
        day = str(item.get('dateET') or item.get('date') or '')[:10]
        if cutoff and day and day >= cutoff[:10]:
            continue
        out.append({
            'dateET': day,
            'actual': actual,
            'previous': str(item.get('previous') or '').strip(),
        })
    out.sort(key=lambda r: r.get('dateET') or '', reverse=True)
    return out[:limit]


def _parse_month_label(text):
    s = re.sub(r'\s+', ' ', (text or '').strip()).rstrip('.')
    m = re.match(r'^(\d{4})-(\d{2})(?:-\d{2})?$', s)
    if m:
        return f'{m.group(1)}-{m.group(2)}'
    m = re.match(r'^(\d{1,2})/(\d{4})$', s)
    if m and 1 <= int(m.group(1)) <= 12:
        return f'{int(m.group(2)):04d}-{int(m.group(1)):02d}'
    m = re.match(r'^([A-Za-z]+)\.?\s+(\d{4})$', s)
    if m:
        mon = _MONTH_NAMES.get(m.group(1).lower())
        if mon:
            return f'{int(m.group(2)):04d}-{mon:02d}'
    m = re.match(r'^([A-Za-z]+)\.?\s+(\d{2})$', s)
    if m:
        mon = _MONTH_NAMES.get(m.group(1).lower())
        if mon:
            return f'20{int(m.group(2)):02d}-{mon:02d}'
    return None


def _parse_float_cell(text):
    if _parse_month_label(text) is not None:
        return None
    cleaned = (text or '').replace(',', '').strip()
    m = re.match(r'^([-+]?\d+(?:\.\d+)?)\s*%?[*†‡]?$', cleaned)
    if not m:
        return None
    val = float(m.group(1))
    return val if math.isfinite(val) else None


def _map_cleveland_col(header):
    h = re.sub(r'\s+', ' ', (header or '').strip().lower())
    if 'core' in h and 'cpi' in h:
        return 'coreCpi'
    if 'cpi' in h:
        return 'cpi'
    if 'core' in h and 'pce' in h:
        return 'corePce'
    if 'pce' in h:
        return 'pce'
    return None


def parse_cleveland_nowcast(text):
    """Parse Cleveland Fed Inflation Nowcasting JSON or HTML page into MoM/YoY monthly dicts."""
    raw = (text or '').strip()
    if not raw:
        raise ValueError('Empty Cleveland Fed response.')

    if raw.startswith('{'):
        data = json.loads(raw)
        mom = data.get('monthOverMonth') or data.get('mom') or {}
        yoy = data.get('yearOverYear') or data.get('yoy') or {}
        if not mom and not yoy:
            raise ValueError('Cleveland Fed JSON missing monthOverMonth/yearOverYear.')
        months = sorted(set(mom) | set(yoy))
        latest_m = months[-1] if months else None
        return {
            'available': True,
            'source': 'Cleveland Fed Inflation Nowcast',
            'url': CLEVELAND_NOWCAST_URL,
            'monthOverMonth': mom,
            'yearOverYear': yoy,
            'latestMonth': latest_m,
            'latestMom': mom.get(latest_m) if latest_m else None,
            'latestYoy': yoy.get(latest_m) if latest_m else None,
        }

    mom = {}
    yoy = {}
    for match in re.finditer(r'<table\b[^>]*>(.*?)</table>', raw, re.I | re.S):
        table_html = match.group(1)
        prefix_ctx = html.unescape(re.sub(r'<[^>]+>', ' ', raw[max(0, match.start() - 350):match.start()])).lower()
        rows_html = re.findall(r'<tr\b[^>]*>(.*?)</tr>', table_html, re.I | re.S)
        if len(rows_html) < 2:
            continue
        parsed_rows = []
        for r_html in rows_html:
            cells = [
                html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', c))).strip()
                for c in re.findall(r'<t[hd]\b[^>]*>(.*?)</t[hd]>', r_html, re.I | re.S)
            ]
            if cells:
                parsed_rows.append(cells)
        if len(parsed_rows) < 2:
            continue

        header_idx = None
        col_map = {}
        for idx, cells in enumerate(parsed_rows[:3]):
            mapped = {ci: _map_cleveland_col(cell) for ci, cell in enumerate(cells)}
            mapped = {ci: k for ci, k in mapped.items() if k}
            if mapped:
                header_idx = idx
                col_map = mapped
                break
        if header_idx is None:
            continue

        header_text = ' '.join(parsed_rows[header_idx]).lower() + ' ' + prefix_ctx
        header_len = len(parsed_rows[header_idx])
        table_data = {}
        numeric_vals = []
        for cells in parsed_rows[header_idx + 1:]:
            ym, ym_ci = None, None
            for ci, cell in enumerate(cells):
                ym = _parse_month_label(cell)
                if ym:
                    ym_ci = ci
                    break
            if not ym:
                continue
            col_offset = 1 if (ym_ci == 0 and 0 in col_map and len(cells) == header_len + 1) else 0
            entry = {}
            for ci, metric in col_map.items():
                target_ci = ci + col_offset
                if target_ci == ym_ci or target_ci >= len(cells):
                    continue
                if _parse_month_label(cells[target_ci]) is not None:
                    continue
                val = _parse_float_cell(cells[target_ci])
                if val is not None:
                    entry[metric] = round(val, 4)
                    numeric_vals.append(abs(val))
            if entry:
                table_data[ym] = entry

        if not table_data:
            continue
        is_yoy = bool(re.search(r'year[- ]over[- ]year|\byoy\b|12[- ]month', header_text))
        is_mom = bool(re.search(r'month[- ]over[- ]month|\bmom\b', header_text))
        if is_yoy and not is_mom:
            yoy.update(table_data)
        elif is_mom and not is_yoy:
            mom.update(table_data)
        else:
            avg_abs = sum(numeric_vals) / len(numeric_vals) if numeric_vals else 0.0
            if avg_abs >= 1.2:
                yoy.update(table_data)
            else:
                mom.update(table_data)

    if not mom and not yoy:
        raise ValueError('Could not parse Cleveland Fed Inflation Nowcast tables.')
    months = sorted(set(mom) | set(yoy))
    latest_m = months[-1] if months else None
    return {
        'available': True,
        'source': 'Cleveland Fed Inflation Nowcast',
        'url': CLEVELAND_NOWCAST_URL,
        'monthOverMonth': mom,
        'yearOverYear': yoy,
        'latestMonth': latest_m,
        'latestMom': mom.get(latest_m) if latest_m else None,
        'latestYoy': yoy.get(latest_m) if latest_m else None,
    }


def fetch_cleveland_nowcast(now=None, http_fn=http_get, cache_path=None, allow_network=True):
    """Fetch & 6h-cache Cleveland Fed Inflation Nowcasts with graceful offline fallback."""
    now = now or datetime.now(timezone.utc)
    path = cache_path or (CACHE / 'cleveland_nowcast.json')
    saved = None
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass

    if saved and saved.get('available') and saved.get('fetchedAt'):
        try:
            if now - datetime.fromisoformat(saved['fetchedAt']) < TTL:
                return {**saved, 'stale': False}
        except ValueError:
            pass

    if not allow_network:
        if saved and saved.get('available'):
            return {**saved, 'stale': True}
        return {'available': False, 'reason': 'offline'}

    try:
        raw = http_fn(CLEVELAND_NOWCAST_URL, timeout=15)
        parsed = parse_cleveland_nowcast(raw)
        stamp = now.isoformat(timespec='seconds')
        payload = {**parsed, 'fetchedAt': stamp, 'retrievedAt': stamp}
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, payload)
        return {**payload, 'stale': False}
    except Exception as exc:
        if saved and saved.get('available'):
            return {**saved, 'stale': True}
        return {'available': False, 'reason': str(exc) or 'unavailable'}


def _load_ism_snapshot(kind, cutoff):
    key = 'services' if kind == 'services' else 'ism'
    path = ROOT / 'data' / 'ism_verified.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        item = (data.get('series') or {}).get(key)
        if not item:
            return None
        vals = [[d, v] for d, v in (item.get('values') or []) if d <= cutoff]
        if not vals:
            return None
        return {
            'id': key,
            'url': item.get('url'),
            'verifiedOn': data.get('verified_on'),
            'readings': vals[-SHOWN:],
        }
    except (OSError, ValueError):
        return None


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


def for_event(event, now=None, fetch=download, cleveland_fetch=None, fed_rows=None):
    """Leading indicators for this release, as the model will see them. Never raises."""
    now = now or datetime.now(timezone.utc)
    title = event.get('title')
    kind, ids = kind_of(title)
    if not kind:
        return {'kind': None, 'series': [], 'note': 'No free leading indicators are mapped to this release.'}
    cutoff = (event.get('date') or now.isoformat())[:10]
    ref_period = infer_reference_period(title, cutoff)
    ref_month = None if ref_period['isWeekly'] else ref_period['endMonth']
    raw_rows_by_id = {}

    def one(series_id):
        label, change, monthly = SERIES[series_id]
        cadence = SERIES_CADENCE.get(series_id, 'monthly')
        sa = SEASONAL_ADJUSTMENT.get(series_id, 'SA')
        entry = {
            'id': series_id,
            'label': label,
            'url': f'https://fred.stlouisfed.org/series/{series_id}',
            'change': '% change from prior' if change == 'pct' else 'change from prior',
            'seasonalAdjustment': sa,
            'cadence': cadence,
        }
        try:
            rows, fetched, stale = cached_rows(series_id, now, fetch)
        except Exception:
            return {**entry, 'available': False}, None
        limit = SHOWN_WEEKLY if (cadence == 'weekly' and not monthly) else SHOWN
        shown = readings(rows, change, monthly, cutoff, limit=limit, ref_month=ref_month)
        if not shown:
            return {**entry, 'available': False}, rows

        filtered = [(str(d)[:10], float(v)) for d, v in rows if str(d)[:10] <= cutoff]
        if monthly:
            main_rows = [(d, v) for d, v in filtered if not ref_month or d[:7] <= ref_month]
            base_rows = monthly_average(main_rows)
            partial_rows = [(d, v) for d, v in filtered if ref_month and d[:7] > ref_month]
            if partial_rows:
                latest_pm = max(d[:7] for d, _ in partial_rows)
                pm_vals = [v for d, v in partial_rows if d[:7] == latest_pm]
                entry['currentMonthPartial'] = {
                    'month': latest_pm,
                    'avg': round(sum(pm_vals) / len(pm_vals), 4),
                    'obsCount': len(pm_vals),
                }
        else:
            base_rows = filtered

        entry.update(_yoy_context(series_id, change, base_rows))
        if series_id == 'ADPMNUSNERSA':
            entry['note'] = 'NSA series: compare YoY change against SA PAYEMS rather than raw MoM diff.'
        if kind in ('payrolls', 'claims') and series_id in ('ICSA', 'CCSA') and ref_month:
            ref_wk = bls_reference_week_comparison(filtered, ref_month)
            if ref_wk:
                entry['blsReferenceWeek'] = ref_wk

        return {
            **entry,
            'available': True,
            'columns': ['date', 'value', 'change'],
            'readings': shown,
            'retrievedAt': fetched,
            **({'stale': True} if stale else {}),
        }, rows

    with ThreadPoolExecutor(max_workers=len(ids)) as pool:
        results = list(pool.map(one, ids))
    series = []
    for sid, (entry, rows) in zip(ids, results):
        series.append(entry)
        if rows is not None:
            raw_rows_by_id[sid] = rows

    out = {
        'kind': kind,
        'source': 'FRED (St. Louis Fed)',
        'cutoff': cutoff,
        'referencePeriod': ref_period,
        'series': series,
        'used': [s['id'] for s in series if s['available']],
        'historicalActuals': historicalActuals(title, cutoff=cutoff),
    }

    if kind in ('cpi', 'pce', 'inflation_exp'):
        if cleveland_fetch is not None:
            clev = fetch_cleveland_nowcast(now, http_fn=cleveland_fetch, allow_network=True)
        elif fetch is download:
            clev = fetch_cleveland_nowcast(now, http_fn=http_get, allow_network=True)
        else:
            clev = fetch_cleveland_nowcast(now, allow_network=False)
        out['officialNowcasts'] = {'clevelandFed': clev}
    elif kind in ('gdp', 'gdp_price'):
        gdpnow = next((s for s in series if s['id'] == 'GDPNOW' and s.get('available')), None)
        if gdpnow:
            out['officialNowcasts'] = {'gdpNow': {'latest': gdpnow['readings'][-1], 'seriesId': 'GDPNOW'}}

    if kind in ('services', 'manufacturing') and 'ism' in (title or '').lower():
        snap = _load_ism_snapshot(kind, cutoff)
        if snap:
            out['ismSnapshot'] = snap

    if kind in ('fed', 'cpi', 'pce', 'payrolls'):
        if fed_rows is not None:
            f_rows = fed_rows
        else:
            f_rows = dict(raw_rows_by_id)
            missing_fed = [sid for sid in _FED_CONTEXT_IDS if sid not in f_rows]
            for sid in missing_fed:
                try:
                    f_rows[sid] = cached_rows(sid, now, fetch)[0]
                except Exception:
                    pass
        out['fedContext'] = fed.fed_macro_context(f_rows, cutoff=cutoff)

    return out


if __name__ == '__main__':
    import sys
    print(json.dumps(for_event({'title': ' '.join(sys.argv[1:]) or 'Non-Farm Employment Change',
                                'date': date.today().isoformat()}), indent=2))
