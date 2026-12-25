"""Multi-currency macro scorecards and a central bank tracker.

Free, no-key, official or OECD-via-FRED sources only. Every input carries its source,
latest date and URL; anything that cannot be downloaded is reported as unavailable with
the reason instead of being estimated.

Scoring mirrors the USD scorecard (web/features/macro/calculations.ts):
  each input -> clamp(score, -10, 10); pillar = mean of available inputs;
  net = (growth*0.25 + inflation*0.35 + employment*0.20 + monetary*0.20) * 10.
Adaptations (documented in ADAPTATIONS and shown in the UI):
  * growth: real GDP % y/y vs 1.5% trend, x2 (USD uses annualised q/q vs 2%, x2);
  * inflation: headline CPI y/y vs 2%, x3 (same as USD);
  * employment: unemployment-rate change over 12 months, -0.2pp = +1 (USD uses payrolls);
  * monetary: policy rate (rate-2.25)*2.2 and 10y yield (y-2.5)*2.4 (same as USD);
  * if a whole pillar is unavailable, the remaining weights are rescaled and the
    currency is marked partial.
"""
from datetime import date, datetime, timedelta, timezone
import csv
import io
import json
import re
import html as htmllib

from config import (ABS_CPI_URL, BIS_CBPOL_URL, BOE_IADB_CSV, BOJ_HOME_URL, ESTAT_API, ESTAT_CPI_PARAMS, ESTAT_CPI_STATS_ID,
                    EUR_HICP_CHECK_FETCH, EUR_HICP_CORE_FETCH, EUR_HICP_FETCH, FRED_CSV_URL, FRED_SERIES_URL, FX_SCORECARDS_TTL_H,
                    HICP_CHECK_TOLERANCE, JP_CPI_FF_TITLE, JP_CPI_PAGE, MOF_JGB_URL, SNB_10Y_URL,
                    SONIA_DAYCOUNT, SONIA_INDEX_CODE, SONIA_TERM_DAYS, TIMEOUT_FX)
from http_util import http_get
WEIGHTS = {'growth': 0.25, 'inflation': 0.35, 'employment': 0.20, 'monetary': 0.20}
ADAPTATIONS = [
    'Every currency, including USD, uses the same five inputs: GDP y/y, CPI y/y, unemployment 12-month change, policy rate and 10y yield.',
    'Growth uses real GDP % change vs a year earlier (trend 1.5%, x2).',
    'Employment uses the 12-month change in the unemployment rate (-0.2pp = +1).',
    'Inflation is CPI y/y vs 2%, x3. Japan uses national core CPI (ex fresh food), the Statistics Bureau policy measure.',
    'If a whole pillar is unavailable its weight is spread over the remaining pillars and the score is marked partial.',
    'Where only q/q GDP growth is published (OECD via FRED), y/y is compounded from the last four quarters.',
    'The Overview USD scorecard stays on its 14-indicator formula; FX strength uses the comparable five-input USD score.',
]
FRED_URL = FRED_CSV_URL


def clamp(v, lo=-10.0, hi=10.0):
    return max(lo, min(hi, v))


def _get(url, timeout=TIMEOUT_FX):
    # FRED stalls on browser user agents; the BoE/BoJ/SNB pages want one.
    return http_get(url, timeout=timeout, browser='stlouisfed.org' not in url)


# ---------- parsers (pure, fixture-tested) ----------
def parse_fred_csv(text):
    rows = []
    for r in csv.reader(io.StringIO(text)):
        if len(r) < 2 or not re.match(r'\d{4}-\d{2}-\d{2}', r[0]):
            continue
        try:
            rows.append((r[0], float(r[1])))
        except ValueError:
            continue
    return rows


def parse_abs_csv(text):
    """ABS SDMX csvfilewithlabels -> [(YYYY-MM-01, value)]; quarters map to their first month."""
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        p, v = r.get('TIME_PERIOD', ''), r.get('OBS_VALUE', '')
        m = re.fullmatch(r'(\d{4})-Q([1-4])', p) or re.fullmatch(r'(\d{4})-(\d{2})', p)
        if not m or not v:
            continue
        month = (int(m.group(2)) - 1) * 3 + 1 if 'Q' in p else int(m.group(2))
        rows.append((f'{m.group(1)}-{month:02d}-01', float(v)))
    return sorted(rows)


def yoy_from_index(rows, periods):
    """Percent change versus `periods` observations earlier (4 for quarterly, 12 for monthly)."""
    if len(rows) <= periods:
        return None
    return (rows[-1][0], (rows[-1][1] / rows[-1 - periods][1] - 1) * 100)


def parse_ecb_csv(text):
    rows = [(r['TIME_PERIOD'], float(r['OBS_VALUE'])) for r in csv.DictReader(io.StringIO(text))
            if r.get('OBS_VALUE') not in (None, '', 'NaN')]
    return sorted(_norm(d, v) for d, v in rows)


def _norm(d, v):
    if re.fullmatch(r'\d{4}-\d{2}', d):
        d += '-01'
    m = re.fullmatch(r'(\d{4})[ -]?Q([1-4])', d)
    if m:
        d = f'{m.group(1)}-{(int(m.group(2)) - 1) * 3 + 1:02d}-01'
    return (d, v)


def parse_ons(text, freq):
    data = json.loads(text)
    key = {'M': 'months', 'Q': 'quarters'}[freq]
    out = []
    for p in data.get(key, []):
        try:
            v = float(p['value'])
        except (KeyError, ValueError):
            continue
        if freq == 'M':
            d = datetime.strptime(p['date'], '%Y %b').date().isoformat()
        else:
            d = _norm(p['date'].replace(' ', ''), v)[0]
        out.append((d, v))
    return sorted(out)


def parse_boe(text):
    out = []
    for r in csv.reader(io.StringIO(text)):
        if len(r) < 2:
            continue
        try:
            out.append((datetime.strptime(r[0].strip(), '%d %b %Y').date().isoformat(), float(r[1])))
        except ValueError:
            continue
    return sorted(out)


def parse_valet(text, series):
    obs = json.loads(text).get('observations', [])
    return sorted((o['d'], float(o[series]['v'])) for o in obs if o.get(series, {}).get('v') not in (None, ''))


def parse_snb(text, code):
    out = []
    for line in text.splitlines():
        parts = [p.strip('"') for p in line.split(';')]
        if len(parts) == 3 and parts[1] == code and parts[2] not in ('',):
            try:
                out.append(_norm(parts[0], float(parts[2])))
            except ValueError:
                pass
    return sorted(out)


def parse_snb_warehouse(text):
    """SNB warehouse CSV: Date is the first column and the observation is the last column."""
    out = []
    for line in text.splitlines():
        parts = [p.strip('"') for p in line.split(';')]
        if len(parts) >= 2 and re.fullmatch(r'\d{4}-\d{2}-\d{2}', parts[0]) and parts[-1] not in ('',):
            try:
                out.append((parts[0], float(parts[-1])))
            except ValueError:
                pass
    return sorted(out)


def parse_bis_cbpol(text):
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        d, v = r.get('TIME_PERIOD', ''), r.get('OBS_VALUE', '')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', d) or v in (None, '', 'NaN'):
            continue
        try:
            rows.append((d, float(v)))
        except ValueError:
            continue
    return sorted(rows)


def parse_mof_jgb(text, tenor='10Y'):
    rows = list(csv.reader(io.StringIO(text)))
    header = next((r for r in rows if r and r[0].strip() == 'Date'), None)
    if not header or tenor not in header:
        return []
    idx = header.index(tenor)
    out = []
    for r in rows:
        if len(r) <= idx or not re.fullmatch(r'\d{4}/\d{1,2}/\d{1,2}', (r[0] or '').strip()):
            continue
        try:
            y, m, d = (int(x) for x in r[0].strip().split('/'))
            out.append((date(y, m, d).isoformat(), float(r[idx])))
        except ValueError:
            continue
    return sorted(out)


def parse_jp_cpi_page(html):
    """Latest national core CPI y/y from the Statistics Bureau monthly release page."""
    text = _txt(html)
    month = re.search(r'(\d{4})年（令和\d+年）(\d{1,2})月分', text)
    core = re.search(r'生鮮食品を除く総合指数.*?前年同月比は\s*([0-9]+(?:\.[0-9]+)?)\s*[％%]', text)
    if not month or not core:
        raise ValueError('Japan CPI page could not be parsed.')
    return [(f'{month.group(1)}-{int(month.group(2)):02d}-01', float(core.group(1)))]


def apply_boj_guideline(rows, page):
    """Overlay the announced BoJ call-rate guideline when it is newer than the BIS print."""
    found = re.search(r'uncollateralized overnight call rate to remain at around ([0-9]+(?:\.[0-9]+)?) percent', _txt(page), re.I)
    if not found:
        return rows
    rate = float(found.group(1))
    if rows and abs(rows[-1][1] - rate) < 1e-9:
        return rows
    stamp = date.today().isoformat()
    if rows and rows[-1][0] >= stamp:
        return rows[:-1] + [(rows[-1][0], rate)]
    return list(rows) + [(stamp, rate)]


def parse_eurostat(text):
    d = json.loads(text)
    idx = d['dimension']['time']['category']['index']
    vals = d.get('value', {})
    return sorted(_norm(t, float(vals[str(i)])) for t, i in idx.items() if str(i) in vals)


def _txt(page):
    page = re.sub(r'(?s)<(script|style).*?</\1>', ' ', page)
    return htmllib.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', page)))


MON = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}


def parse_ecb_meetings(page):
    t = _txt(page)
    out = [f'{y}-{m}-{d}' for d, m, y in re.findall(r'(\d{2})/(\d{2})/(\d{4}) Governing Council of the ECB: monetary policy meeting[^0-9]*?\(Day 2\)', t)]
    return sorted(set(out))


def parse_boe_meetings(page):
    t = _txt(page)
    out = []
    parts = re.split(r'(\d{4}) confirmed dates', t)
    for i in range(1, len(parts) - 1, 2):
        year = int(parts[i])
        body = parts[i + 1].split('confirmed dates')[0]
        body = re.split(r'\d{4} (?:confirmed|provisional) dates|Current Bank Rate', body)[0]
        for d, m in re.findall(r'(?:Monday|Tuesday|Wednesday|Thursday|Friday) (\d{1,2}) ([A-Z][a-z]+)', body):
            if m[:3].lower() in MON:
                out.append(date(year, MON[m[:3].lower()], int(d)).isoformat())
    return sorted(set(out))


def parse_boj_meetings(page):
    t = _txt(page)
    out = []
    parts = re.split(r'Table : (\d{4}) Date of MPM', t)
    for i in range(1, len(parts) - 1, 2):
        year = int(parts[i])
        body = parts[i + 1]
        # Meeting dates are two-day spans like "Jan. 22 (Thurs.), 23 (Fri.)"; the second day is the decision.
        for m, _d1, d2 in re.findall(r'([A-Z][a-z]{2,4})\.? (\d{1,2}) \([A-Za-z.]+\), (\d{1,2}) \(', body):
            if m[:3].lower() in MON:
                out.append(date(year, MON[m[:3].lower()], int(d2)).isoformat())
    return sorted(set(out))


def parse_snb_meetings(page):
    t = _txt(page)
    out = [f'{y}-{m}-{d}' for d, m, y in re.findall(r'(\d{2})\.(\d{2})\.(\d{4}) \d{2}:\d{2} Monetary policy assessment', t)]
    return sorted(set(out))


# ---------- derived values ----------
def yoy_from_qoq(rows):
    if len(rows) < 4:
        return None
    g = 1.0
    for _, v in rows[-4:]:
        g *= 1 + v / 100
    return (rows[-1][0], (g - 1) * 100)


def change_over(rows, months=12):
    """Latest value minus the value ~months earlier (monthly or quarterly rows)."""
    if len(rows) < 2:
        return None
    d, v = rows[-1]
    y, m = int(d[:4]), int(d[5:7]) - months
    while m <= 0:
        y, m = y - 1, m + 12
    target = f'{y}-{m:02d}'
    prior = [r for r in rows if r[0][:7] <= target]
    return (d, v - prior[-1][1]) if prior else None


def last_change(rows):
    """Most recent date the series value changed, with the size of the move."""
    for i in range(len(rows) - 1, 0, -1):
        if abs(rows[i][1] - rows[i - 1][1]) > 1e-9:
            return dict(date=rows[i][0], change=round(rows[i][1] - rows[i - 1][1], 4), previous=rows[i - 1][1])
    return None


def stance_trend(rows, today):
    """Direction of policy-rate changes over the past 12 months."""
    cutoff = f'{today.year - 1}-{today.month:02d}-{today.day:02d}'
    moves = [rows[i][1] - rows[i - 1][1] for i in range(1, len(rows)) if rows[i][0] >= cutoff and abs(rows[i][1] - rows[i - 1][1]) > 1e-9]
    if not moves:
        return 'On hold (no change in 12 months)'
    ups, downs = sum(m > 0 for m in moves), sum(m < 0 for m in moves)
    latest = 'hike' if moves[-1] > 0 else 'cut'
    if ups and not downs:
        return f'Tightening ({ups} hike{"s" if ups > 1 else ""} in 12 months)'
    if downs and not ups:
        return f'Easing ({downs} cut{"s" if downs > 1 else ""} in 12 months)'
    return f'Mixed ({ups} up, {downs} down; latest a {latest})'


def proxy_read(proxy, rate):
    if proxy is None or rate is None:
        return None
    gap = proxy - rate
    if gap > 0.15:
        txt = 'market proxy above policy rate: pricing hikes'
    elif gap < -0.15:
        txt = 'market proxy below policy rate: pricing cuts'
    else:
        txt = 'market proxy near policy rate: pricing a hold'
    return dict(gap=round(gap, 3), read=txt)


def _age_days(d, today):
    try:
        return (today - date.fromisoformat(d)).days
    except (TypeError, ValueError):
        return 10 ** 6


# ---------- input specs ----------
def fred(sid):
    return dict(kind='fred', id=sid, url=FRED_SERIES_URL.format(sid), provider='OECD via FRED')


def ecb(key, label):
    flow, k = key.split('/', 1)
    return dict(kind='ecb', id=key, url=f'https://data.ecb.europa.eu/data/datasets/{flow}/{key.replace("/", ".")}', provider='ECB Data Portal',
                fetch=f'https://data-api.ecb.europa.eu/service/data/{key}?startPeriod=2023-01&format=csvdata', label=label)


def unavailable(reason):
    return dict(kind='none', reason=reason)


def bis_policy(area, label):
    return dict(kind='bis', id=f'WS_CBPOL D.{area}', area=area, provider='BIS', label=label,
                url='https://data.bis.org/topics/CBPOL/data', fetch=BIS_CBPOL_URL.format(area))


CURRENCIES = {
    'USD': dict(name='United States', bank='Fed', inputs=dict(
        gdp={**fred('A191RO1Q156NBEA'), 'provider': 'BEA via FRED', 'label': 'Real GDP y/y', 'transform': 'level'},
        cpi={**fred('CPIAUCSL'), 'provider': 'BLS via FRED', 'label': 'CPI y/y', 'transform': 'index_yoy', 'periods': 12},
        unemployment={**fred('UNRATE'), 'provider': 'BLS via FRED', 'label': 'Unemployment rate', 'transform': 'level'},
        policy={**fred('DFEDTARU'), 'provider': 'Federal Reserve via FRED', 'label': 'Fed funds target (upper bound)', 'transform': 'level'},
        y10={**fred('DGS10'), 'provider': 'US Treasury via FRED', 'label': '10y Treasury yield', 'transform': 'level'},
        proxy={**fred('DGS2'), 'provider': 'US Treasury via FRED', 'label': '2y Treasury yield', 'transform': 'level'})),
    'EUR': dict(name='Euro area', bank='ECB', inputs=dict(
        gdp=dict(kind='eurostat', id='namq_10_gdp EA20 CLV_PCH_SM', provider='Eurostat', transform='level',
                 url='https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table',
                 fetch='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/namq_10_gdp?geo=EA20&unit=CLV_PCH_SM&s_adj=SCA&na_item=B1GQ&sinceTimePeriod=2023-Q1'),
        cpi=dict(kind='eurostat_hicp', id='prc_hicp_minr EA TOTAL RCH_A', provider='Eurostat', label='HICP y/y (ECOICOP ver.2)', transform='level',
                 url='https://ec.europa.eu/eurostat/databrowser/view/prc_hicp_minr/default/table', fetch=EUR_HICP_FETCH,
                 core=EUR_HICP_CORE_FETCH, check=EUR_HICP_CHECK_FETCH),
        unemployment={**ecb('LFSI/M.I9.S.UNEHRT.TOTAL0.15_74.T', 'Unemployment rate'), 'transform': 'level'},
        policy={**ecb('FM/D.U2.EUR.4F.KR.DFR.LEV', 'Deposit facility rate'), 'transform': 'level'},
        y10={**ecb('YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y', '10y AAA govt yield'), 'transform': 'level'},
        proxy={**ecb('YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y', '2y AAA govt yield'), 'transform': 'level', 'label': '2y AAA euro area govt yield'})),
    'GBP': dict(name='United Kingdom', bank='BoE', inputs=dict(
        gdp=dict(kind='ons', id='IHYR', freq='Q', provider='ONS', url='https://www.ons.gov.uk/economy/grossdomesticproductgdp/timeseries/ihyr/pn2',
                 fetch='https://www.ons.gov.uk/economy/grossdomesticproductgdp/timeseries/ihyr/pn2/data'),
        cpi=dict(kind='ons', id='D7G7', freq='M', provider='ONS', url='https://www.ons.gov.uk/economy/inflationandpriceindices/timeseries/d7g7/mm23',
                 fetch='https://www.ons.gov.uk/economy/inflationandpriceindices/timeseries/d7g7/mm23/data'),
        unemployment=dict(kind='ons', id='MGSX', freq='M', provider='ONS', url='https://www.ons.gov.uk/employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms',
                          fetch='https://www.ons.gov.uk/employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms/data'),
        policy=dict(kind='boe', id='IUDBEDR', provider='Bank of England', label='Bank Rate', url='https://www.bankofengland.co.uk/boeapps/database/fromshowcolumns.asp?SeriesCodes=IUDBEDR',
                    fetch='https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Jan/2023&Dateto=now&SeriesCodes=IUDBEDR&CSVF=TN&UsingCodes=Y'),
        y10=dict(kind='boe', id='IUDMNPY', provider='Bank of England', label='10y nominal par yield',
                 url='https://www.bankofengland.co.uk/boeapps/database/fromshowcolumns.asp?SeriesCodes=IUDMNPY',
                 fetch=BOE_IADB_CSV.format(start='01/Jan/2023', code='IUDMNPY')),
        proxy=dict(kind='sonia3m', id=f'{SONIA_INDEX_CODE} 3m compounded', provider='Bank of England', label='3m compounded SONIA',
                   url=f'https://www.bankofengland.co.uk/boeapps/database/fromshowcolumns.asp?SeriesCodes={SONIA_INDEX_CODE}',
                   fetch=BOE_IADB_CSV.format(start='01/Jan/2025', code=SONIA_INDEX_CODE),
                   note=f'(index_t / index_t-{SONIA_TERM_DAYS}d - 1) x {SONIA_DAYCOUNT}/{SONIA_TERM_DAYS}; backward-looking, replaces the OECD 3m series that stopped updating.'))),
    'JPY': dict(name='Japan', bank='BoJ', inputs=dict(
        gdp={**fred('NAEXKP01JPQ657S'), 'transform': 'qoq_to_yoy'},
        cpi=dict(kind='jp_cpi', id='Japan core CPI y/y', provider='Statistics Bureau of Japan', label='Core CPI y/y (ex fresh food)', transform='level',
                 url=JP_CPI_PAGE,
                 note='National CPI excluding fresh food, from the Statistics Bureau monthly release.'),
        unemployment=fred('LRHUTTTTJPM156S'),
        policy={**bis_policy('JP', 'BoJ call-rate guideline'), 'kind': 'boj_policy'},
        y10=dict(kind='mof_jgb', id='JGB 10Y', provider='Ministry of Finance Japan', label='10y JGB yield',
                 url='https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/index.htm', fetch=MOF_JGB_URL),
        proxy={**fred('IR3TIB01JPM156N'), 'label': '3m interbank rate (OECD)'})),
    'AUD': dict(name='Australia', bank='RBA', inputs=dict(
        gdp={**fred('NAEXKP01AUQ657S'), 'transform': 'qoq_to_yoy'},
        cpi=dict(kind='abs', id='CPI 3.10001.10.50.M', provider='ABS', label='CPI y/y (monthly, all groups)', transform='level',
                 url='https://www.abs.gov.au/statistics/economy/price-indexes-and-inflation/consumer-price-index-australia',
                 fetch=ABS_CPI_URL),
        unemployment=fred('LRHUTTTTAUM156S'),
        policy=bis_policy('AU', 'RBA cash rate target'),
        y10=fred('IRLTLT01AUM156N'),
        proxy={**fred('IR3TIB01AUM156N'), 'label': '3m interbank rate (OECD)'})),
    'CAD': dict(name='Canada', bank='BoC', inputs=dict(
        gdp={**fred('NAEXKP01CAQ657S'), 'transform': 'qoq_to_yoy'},
        cpi=dict(kind='valet', id='STATIC_TOTALCPICHANGE', provider='Bank of Canada Valet', url='https://www.bankofcanada.ca/rates/price-indexes/cpi/',
                 fetch='https://www.bankofcanada.ca/valet/observations/STATIC_TOTALCPICHANGE/json?recent=1'),
        unemployment=fred('LRHUTTTTCAM156S'),
        policy=dict(kind='valet', id='V39079', provider='Bank of Canada Valet', label='Target for the overnight rate', url='https://www.bankofcanada.ca/rates/interest-rates/key-variables/',
                    fetch='https://www.bankofcanada.ca/valet/observations/V39079/json?start_date=2023-01-01'),
        y10=dict(kind='valet', id='BD.CDN.10YR.DQ.YLD', provider='Bank of Canada Valet', url='https://www.bankofcanada.ca/rates/interest-rates/canadian-bonds/',
                 fetch='https://www.bankofcanada.ca/valet/observations/BD.CDN.10YR.DQ.YLD/json?recent=5'),
        proxy=dict(kind='valet', id='BD.CDN.2YR.DQ.YLD', provider='Bank of Canada Valet', label='2y Government of Canada yield', url='https://www.bankofcanada.ca/rates/interest-rates/canadian-bonds/',
                   fetch='https://www.bankofcanada.ca/valet/observations/BD.CDN.2YR.DQ.YLD/json?recent=5'))),
    'CHF': dict(name='Switzerland', bank='SNB', inputs=dict(
        gdp={**fred('NAEXKP01CHQ657S'), 'transform': 'qoq_to_yoy'},
        cpi=dict(kind='eurostat_hicp', id='prc_hicp_minr CH TOTAL RCH_A', provider='Eurostat', label='HICP y/y', transform='level',
                 url='https://ec.europa.eu/eurostat/databrowser/view/prc_hicp_minr/default/table',
                 fetch='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?geo=CH&unit=RCH_A&coicop18=TOTAL&sinceTimePeriod=2024-01',
                 core='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?geo=CH&unit=RCH_A&coicop18=TOT_X_NRG_FOOD&sinceTimePeriod=2024-01',
                 check='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/teicp000?geo=CH&unit=PCH_M12'),
        unemployment=dict(kind='eurostat', id='une_rt_m CH', provider='Eurostat', label='Unemployment rate', transform='level',
                          url='https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table',
                          fetch='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/une_rt_m?geo=CH&s_adj=SA&age=TOTAL&sex=T&unit=PC_ACT&sinceTimePeriod=2023-01'),
        policy=dict(kind='snb', id='snbgwdzid ZIGBL', code='ZIGBL', provider='SNB data portal', label='SNB policy rate', url='https://data.snb.ch/en/topics/snb/cube/snbgwdzid',
                    fetch='https://data.snb.ch/api/cube/snbgwdzid/data/csv/en?fromDate=2023-01-01'),
        y10=dict(kind='snb_10y', id='SNB 10y Confederation', provider='SNB data portal', label='10y Confederation yield',
                 url='https://data.snb.ch/en/warehouse/SNB1A', fetch=SNB_10Y_URL),
        proxy={**fred('IR3TIB01CHM156N'), 'label': '3m interbank rate (OECD)'})),
}
USD_BANK = CURRENCIES['USD']

MEETINGS = {
    'Fed': dict(url='https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm', parser='fomc'),
    'ECB': dict(url='https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html', parser=parse_ecb_meetings),
    'BoJ': dict(url='https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm', parser=parse_boj_meetings),
    'BoE': dict(url='https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates', parser=parse_boe_meetings),
    'SNB': dict(url='https://www.snb.ch/en/services-events/digital-services/event-schedule', parser=parse_snb_meetings),
    'RBA': dict(url='https://www.rba.gov.au/schedules-events/board-meeting-schedules.html', unavailable='RBA site returns 403 Forbidden to automated requests.'),
    'BoC': dict(url='https://www.bankofcanada.ca/press/upcoming-events/?event_type=interest-rate-announcement', unavailable='BoC schedule page renders dates with JavaScript; no machine-readable calendar found.'),
}


# ---------- fetching ----------
def fetch_rows(spec, get=_get):
    kind = spec['kind']
    if kind == 'fred':
        from live_data import fetch_fred
        try:
            return fetch_fred(spec['id'])['rows']
        except ValueError:
            return parse_fred_csv(get(FRED_URL.format(spec['id'])))
    if kind == 'ecb':
        return parse_ecb_csv(get(spec['fetch']))
    if kind == 'eurostat':
        return parse_eurostat(get(spec['fetch']))
    if kind == 'eurostat_hicp':
        rows = parse_eurostat(get(spec['fetch']))
        CHECKS[spec['id']] = hicp_check(rows, _try_rows(lambda: parse_eurostat(get(spec['core']))), _try_rows(lambda: parse_eurostat(get(spec['check']))))
        return rows
    if kind == 'sonia3m':
        return sonia_3m(parse_boe(get(spec['fetch'])))
    if kind == 'jp_cpi':
        return jp_cpi_rows(get)
    if kind == 'ons':
        return parse_ons(get(spec['fetch']), spec['freq'])
    if kind == 'boe':
        return parse_boe(get(spec['fetch']))
    if kind == 'valet':
        return parse_valet(get(spec['fetch']), spec['id'])
    if kind == 'abs':
        return parse_abs_csv(get(spec['fetch']))
    if kind == 'snb':
        return parse_snb(get(spec['fetch']), spec['code'])
    if kind == 'snb_10y':
        return parse_snb_warehouse(get(spec['fetch']))
    if kind == 'bis':
        return parse_bis_cbpol(get(spec['fetch']))
    if kind == 'boj_policy':
        rows = parse_bis_cbpol(get(spec['fetch']))
        try:
            return apply_boj_guideline(rows, get(BOJ_HOME_URL))
        except Exception:  # noqa: BLE001 - BIS print is still the official last daily value
            return rows
    if kind == 'mof_jgb':
        return parse_mof_jgb(get(spec['fetch']))
    raise ValueError('unknown source')


CHECKS = {}          # per-run extras attached to an input (cross-checks, core series, actual source)


def _try_rows(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - optional companion series
        return None


def hicp_check(headline, core, check):
    """Core HICP and a teicp000 cross-check for the latest headline month."""
    out = {}
    if not headline:
        return out
    month, val = headline[-1]
    if core:
        out['core'] = dict(date=core[-1][0], value=core[-1][1])
    if check:
        same = [v for d, v in check if d == month]
        out['crossCheck'] = dict(dataset='teicp000', value=same[0] if same else None, date=check[-1][0],
                                 agrees=bool(same) and abs(same[0] - val) <= HICP_CHECK_TOLERANCE)
    return out


def sonia_3m(index_rows, days=SONIA_TERM_DAYS, basis=SONIA_DAYCOUNT):
    """Backward-looking 3m compounded SONIA (% a.y.) from the BoE compounded index, one value per index date."""
    from bisect import bisect_right
    dates = [date.fromisoformat(d) for d, _ in index_rows]
    out = []
    for i, (d, v) in enumerate(index_rows):
        target = dates[i] - timedelta(days=days)
        j = bisect_right(dates, target) - 1
        if j < 0 or (target - dates[j]).days > 5:          # need an index print within 5 days of t-91d
            continue
        span = (dates[i] - dates[j]).days
        out.append((d, round((v / index_rows[j][1] - 1) * basis / span * 100, 4)))
    return out


def ff_reference_month(release_iso):
    """Japan's national CPI is published in the month after the one it measures."""
    d = date.fromisoformat(release_iso[:10])
    first = d.replace(day=1) - timedelta(days=1)
    return first.replace(day=1).isoformat()


def jp_cpi_from_ff(events, title=JP_CPI_FF_TITLE):
    from event_parsing import parse_number
    rows = {}
    for e in events:
        if e.get('currency') == 'JPY' and e.get('title') == title and parse_number(e.get('actual')) is not None:
            rows[ff_reference_month(e['date'])] = parse_number(e['actual'])
    return sorted(rows.items())


def _jp_cpi_page():
    from urllib.request import Request
    from http_util import open_url
    from config import UA_BROWSER
    with open_url(Request(JP_CPI_PAGE, headers={'User-Agent': UA_BROWSER}), timeout=20) as response:
        raw = response.read(2_000_000)
    for enc in ('cp932', 'shift_jis', 'utf-8'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('cp932', 'ignore')


def jp_cpi_rows(get=_get):
    """Statistics Bureau monthly page first, then e-Stat if keyed, then ForexFactory actuals."""
    try:
        rows = parse_jp_cpi_page(_jp_cpi_page())
        if rows:
            CHECKS['Japan core CPI y/y'] = dict(source='Statistics Bureau of Japan', provider='Statistics Bureau of Japan')
            return rows
    except Exception as e:  # noqa: BLE001 - fall through to the next official or interim source
        CHECKS['Japan core CPI y/y'] = dict(pageError=f'Statistics Bureau page failed ({type(e).__name__})')
    from env_util import env_value
    app_id = env_value('ESTAT_APP_ID')
    if app_id:
        try:
            from urllib.parse import urlencode
            q = dict(appId=app_id, statsDataId=ESTAT_CPI_STATS_ID, **ESTAT_CPI_PARAMS)
            vals = json.loads(get(ESTAT_API + '?' + urlencode(q)))['GET_STATS_DATA']['STATISTICAL_DATA']['DATA_INF']['VALUE']
            rows = sorted((f"{v['@time'][:4]}-{v['@time'][6:8]}-01", float(v['$'])) for v in vals if v.get('$') not in (None, '-', ''))
            if rows:
                CHECKS['Japan core CPI y/y'] = dict(source='e-Stat (official)')
                return rows
        except Exception as e:  # noqa: BLE001 - key is in the URL: report the type only
            CHECKS['Japan core CPI y/y'] = dict(estatError=f'e-Stat failed ({type(e).__name__}); using ForexFactory')
    from ff_archive import all_events, refresh as refresh_ff
    try:
        refresh_ff()
    except Exception:  # noqa: BLE001 - archive last-good is still usable
        pass
    CHECKS.setdefault('Japan core CPI y/y', {}).update(source='ForexFactory archive (interim)')
    return jp_cpi_from_ff(all_events())


def build_input(spec, rows, offline=None):
    if spec['kind'] == 'none':
        return dict(available=False, reason=spec['reason'])
    if not rows:
        return dict(available=False, reason=f'{spec["provider"]} {spec["id"]}: no observations returned.', url=spec['url'])
    t = spec.get('transform')
    latest = yoy_from_qoq(rows) if t == 'qoq_to_yoy' else yoy_from_index(rows, spec['periods']) if t == 'index_yoy' else rows[-1]
    if latest is None:
        return dict(available=False, reason='Not enough quarters to compute y/y.', url=spec['url'])
    out = dict(available=True, date=latest[0], value=round(latest[1], 4), provider=spec['provider'], series=spec['id'],
               url=spec['url'], label=spec.get('label'), note=spec.get('note'))
    if CHECKS.get(spec['id']):
        out.update(CHECKS[spec['id']])
        if out.get('source') == 'e-Stat (official)':
            out['provider'] = 'e-Stat (Statistics Bureau of Japan)'
        elif out.get('source') == 'Statistics Bureau of Japan':
            out['provider'] = 'Statistics Bureau of Japan'
        elif out.get('source') == 'ForexFactory archive (interim)':
            out['provider'] = 'ForexFactory (interim)'
    if offline:
        out.update(offline)
    return out


def score_currency(inputs, unemp_change):
    s = {}
    if inputs['gdp']['available']:
        s['gdp'] = clamp((inputs['gdp']['value'] - 1.5) * 2.0)
    if inputs['cpi']['available']:
        s['cpi'] = clamp((inputs['cpi']['value'] - 2.0) * 3.0)
    if unemp_change is not None:
        s['unemployment'] = clamp(-unemp_change * 5.0)
    if inputs['policy']['available']:
        s['policy'] = clamp((inputs['policy']['value'] - 2.25) * 2.2)
    if inputs['y10']['available']:
        s['y10'] = clamp((inputs['y10']['value'] - 2.5) * 2.4)
    pillars = {
        'growth': [s[k] for k in ('gdp',) if k in s],
        'inflation': [s[k] for k in ('cpi',) if k in s],
        'employment': [s[k] for k in ('unemployment',) if k in s],
        'monetary': [s[k] for k in ('policy', 'y10') if k in s],
    }
    avg = {p: (sum(v) / len(v) if v else None) for p, v in pillars.items()}
    used = {p: w for p, w in WEIGHTS.items() if avg[p] is not None}
    total = sum(used.values())
    net = None if not total else sum(avg[p] * w for p, w in used.items()) / total * 10.0
    return dict(inputScores={k: round(v, 3) for k, v in s.items()},
                pillars={p: (None if v is None else round(v, 3)) for p, v in avg.items()},
                score=None if net is None else round(net, 2), partial=len(used) < 4,
                missingPillars=[p for p in WEIGHTS if avg[p] is None])


def bank_entry(bank, ccy, spec_policy, policy_rows, spec_proxy, proxy_in, meetings, today, policy_in=None):
    pol = policy_in or build_input(spec_policy, policy_rows)
    entry = dict(bank=bank, currency=ccy, policy=pol)
    if pol['available'] and spec_policy.get('note'):
        entry['lastChange'] = None
        entry['trend'] = None
        entry['changeReason'] = 'Official decision history is not freely machine-readable; the monthly market rate shown moves without decisions, so last change and trend are not inferred.'
    elif pol['available']:
        lc = last_change(policy_rows)
        entry['lastChange'] = lc
        entry['trend'] = stance_trend(policy_rows, today)
    entry['proxy'] = proxy_in
    entry['proxyRead'] = proxy_read(proxy_in.get('value') if proxy_in.get('available') else None, pol.get('value'))
    if entry['proxyRead'] and _age_days(proxy_in.get('date'), today) > 120:
        entry['proxyRead'] = dict(gap=None, read=f'proxy last published {proxy_in["date"]}; too stale to compare with the current policy rate')
    entry['meetings'] = meetings
    upcoming = [d for d in meetings.get('dates', []) if d >= today.isoformat()]
    entry['nextMeeting'] = upcoming[0] if upcoming else None
    return entry


def build(fetched, meetings, today=None):
    """fetched: {(ccy, field): (rows, offline_or_None) | Exception-string}; pure."""
    today = today or date.today()
    currencies, banks = {}, []
    for ccy, cfg in CURRENCIES.items():
        ins, rows_by = {}, {}
        for field, spec in cfg['inputs'].items():
            got = fetched.get((ccy, field))
            if spec['kind'] == 'none':
                ins[field] = build_input(spec, None)
            elif isinstance(got, tuple):
                rows_by[field] = got[0]
                ins[field] = build_input(spec, got[0], got[1])
            else:
                ins[field] = dict(available=False, reason=str(got or 'Download failed.'), url=spec.get('url'))
        uc = change_over(rows_by['unemployment']) if ins['unemployment']['available'] else None
        if uc:
            ins['unemployment']['change12m'] = round(uc[1], 3)
        sc = score_currency(ins, uc[1] if uc else None)
        currencies[ccy] = dict(name=cfg['name'], bank=cfg['bank'], inputs=ins, **sc)
        banks.append(bank_entry(cfg['bank'], ccy, cfg['inputs']['policy'], rows_by.get('policy', []),
                                cfg['inputs']['proxy'], ins['proxy'], meetings.get(cfg['bank'], {}), today, ins['policy']))
    banks.sort(key=lambda b: (b['bank'] != 'Fed', b['bank']))
    return dict(builtAt=datetime.now(timezone.utc).isoformat(timespec='seconds'), today=today.isoformat(),
                weights=WEIGHTS, adaptations=ADAPTATIONS, currencies=currencies, banks=banks,
                toneRule='Statement tone is not scored: no transparent free text rule was added; stance uses rate changes and the market proxy only.')


def fetch_all(get=_get):
    from feed_cache import with_cache
    fetched = {}
    jobs = [(c, f, s) for c, cfg in CURRENCIES.items() for f, s in cfg['inputs'].items() if s['kind'] != 'none']
    cache_rows = {}
    for ccy, field, spec in jobs:   # sequential: FRED throttles parallel requests
        key = f'fx-{spec["kind"]}-{spec["id"]}'
        if key in cache_rows:
            fetched[(ccy, field)] = cache_rows[key]
            continue
        try:
            rows, off = with_cache(key, lambda s=spec: fetch_rows(s, get) or (_ for _ in ()).throw(ValueError('No observations returned.')))
            fetched[(ccy, field)] = cache_rows[key] = (rows, off)
        except Exception as e:
            fetched[(ccy, field)] = f'{spec["provider"]} {spec["id"]}: {e if isinstance(e, ValueError) else "download failed"}'
    meetings = {}
    for bank, m in MEETINGS.items():
        if 'unavailable' in m:
            meetings[bank] = dict(available=False, reason=m['unavailable'], url=m['url'])
            continue
        try:
            if m['parser'] == 'fomc':
                from event_parsing import parse_fomc
                parser = parse_fomc
            else:
                parser = m['parser']
            dates, off = with_cache(f'fx-meetings-{bank}', lambda u=m['url'], p=parser: p(get(u)) or (_ for _ in ()).throw(ValueError('Calendar page could not be parsed.')))
            meetings[bank] = dict(available=True, dates=dates, url=m['url'], **(off or {}))
        except Exception as e:
            meetings[bank] = dict(available=False, reason=str(e) if isinstance(e, ValueError) else 'Calendar unavailable.', url=m['url'])
    return build(fetched, meetings)


def scorecards(refresh=False, now=None, allow_sync_build=True):
    """Return FX scorecards, preferring last-good cache so HTTP handlers stay under CDN timeouts.

    Returns (payload, needs_refresh). needs_refresh is True when the cache is missing/stale or
    the caller forced a refresh — web callers should rebuild in a background thread and pass
    allow_sync_build=False so a cold miss never blocks the request for minutes.
    """
    from feed_cache import load, save

    now = now or datetime.now(timezone.utc)
    cached = load('fx-scorecards')
    if cached:
        try:
            age_s = (now - datetime.fromisoformat(cached['savedAt'])).total_seconds()
        except (TypeError, ValueError):
            age_s = FX_SCORECARDS_TTL_H * 3600
        payload = dict(cached['payload'])
        try:
            built_age = (now - datetime.fromisoformat(payload.get('builtAt') or cached['savedAt'])).total_seconds()
        except (TypeError, ValueError):
            built_age = FX_SCORECARDS_TTL_H * 3600
        stale = age_s >= FX_SCORECARDS_TTL_H * 3600 or built_age >= FX_SCORECARDS_TTL_H * 3600
        if refresh:
            payload['stale'] = True
            payload['cachedAt'] = cached.get('savedAt')
            payload['refreshing'] = True
            return payload, True
        if stale:
            payload['stale'] = True
            payload['cachedAt'] = cached.get('savedAt')
        return payload, stale

    if not allow_sync_build:
        raise ValueError('FX scorecards cache is empty.')

    payload = fetch_all()
    save('fx-scorecards', payload)
    return payload, False


def refresh_scorecards():
    """Full rebuild used by background jobs."""
    from feed_cache import save
    payload = fetch_all()
    save('fx-scorecards', payload)
    return payload


if __name__ == '__main__':
    import sys
    try:
        force = '--refresh' in sys.argv
        # CLI refresh is synchronous so scripts/tests still get a rebuilt payload.
        if force:
            payload = refresh_scorecards()
        else:
            payload, needs = scorecards(refresh=False)
            if needs:
                payload = refresh_scorecards()
        print(json.dumps(payload, allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'FX scorecard data unavailable.'}))
