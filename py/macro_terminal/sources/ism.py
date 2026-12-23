"""Official ISM manufacturing and services PMI reports.

The public report pages publish a 12-month headline history. Downloads use a browser
user agent. If a page is gated or unreadable, the last verified snapshot is kept.
"""
from datetime import date, datetime, timezone
import json
import re
import time

from config import ROOT
from http_util import http_get

REPORTS = {
    'ism': {
        'path': 'pmi',
        'label': 'Manufacturing PMI',
        'markers': ('THE LAST 12 MONTHS', 'LAST 12 MONTHS'),
    },
    'services': {
        'path': 'services',
        'label': 'Services PMI',
        'markers': ('HISTORY', 'THE LAST 12 MONTHS'),
    },
}
MONTHS = {
    'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
    'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12,
}
MONTH_SLUGS = (
    'january', 'february', 'march', 'april', 'may', 'june',
    'july', 'august', 'september', 'october', 'november', 'december',
)
ROW = re.compile(
    r'<(?:th|td)[^>]*>\s*([A-Za-z]{3,9})\s+(\d{4})\s*</(?:th|td)>\s*'
    r'<td[^>]*>\s*([0-9]+(?:\.[0-9]+)?)\s*</td>',
    re.I,
)
VERIFIED_PATH = ROOT / 'data' / 'ism_verified.json'


def report_url(kind, year, month):
    spec = REPORTS[kind]
    return (
        'https://www.ismworld.org/supply-management-news-and-reports/reports/'
        f'ism-pmi-reports/{spec["path"]}/{MONTH_SLUGS[month - 1]}/'
    )


def gated(html):
    text = html or ''
    low = text.lower()
    return 'captcha_form' in low or 'ecommerce.ismworld.org/sso/login' in low


def parse_history(html, kind):
    """Return [(YYYY-MM-01, value)] oldest-first from an official report page."""
    if gated(html):
        raise ValueError('ISM report page is gated.')
    spec = REPORTS[kind]
    start = -1
    upper = html.upper()
    for marker in spec['markers']:
        start = upper.find(marker)
        if start >= 0:
            break
    if start < 0:
        raise ValueError('ISM history table was not found.')
    window = html[start:start + 6000]
    rows = []
    seen = set()
    for mon, year, value in ROW.findall(window):
        month = MONTHS.get(mon[:3].lower())
        if not month:
            continue
        stamp = f'{int(year):04d}-{month:02d}-01'
        if stamp in seen:
            continue
        number = float(value)
        if not 20 <= number <= 80:
            continue
        seen.add(stamp)
        rows.append((stamp, number))
        if len(rows) == 12:
            break
    if len(rows) < 12:
        raise ValueError('ISM history table is incomplete.')
    rows.sort()
    return rows


def _shift_month(today, back):
    idx = today.year * 12 + today.month - 1 - back
    return idx // 12, idx % 12 + 1


def fetch_latest(kind, today=None, get=None):
    """Download the newest readable official report for one PMI series."""
    today = today or date.today()
    getter = get or (lambda url: http_get(url, timeout=25, browser=True))
    last_error = 'ISM report unavailable.'
    for back in range(0, 4):
        year, month = _shift_month(today, back)
        url = report_url(kind, year, month)
        html = None
        for attempt in range(3):
            try:
                html = getter(url)
                break
            except Exception:
                last_error = 'ISM report download failed.'
                if attempt < 2:
                    time.sleep(1.2)
        if html is None:
            continue
        try:
            values = parse_history(html, kind)
        except Exception as error:
            last_error = str(error) if isinstance(error, ValueError) else 'ISM report download failed.'
            continue
        return dict(url=url, values=values, retrievedAt=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    raise ValueError(last_error)


def _read_verified(path=None):
    return json.loads((path or VERIFIED_PATH).read_text(encoding='utf-8'))


def _write_verified(payload, path=None):
    target = path or VERIFIED_PATH
    tmp = target.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(payload, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    tmp.replace(target)


def load_verified(kind, path=None):
    data = _read_verified(path)
    item = (data.get('series') or {}).get(kind) or {}
    values = [[d, float(v)] for d, v in item.get('values') or []]
    if len(values) < 2:
        raise ValueError('Verified ISM snapshot is incomplete.')
    return dict(
        url=item.get('url'),
        values=[(d, v) for d, v in values],
        retrievedAt=data.get('verified_on'),
        live=False,
    )


def refresh_series(kind, today=None, get=None, path=None, persist=True):
    """Prefer a live official report; keep the verified snapshot if the download fails."""
    try:
        live = fetch_latest(kind, today=today, get=get)
        live['live'] = True
        if persist:
            data = _read_verified(path)
            previous = ((data.get('series') or {}).get(kind) or {}).get('values') or []
            previous_last = previous[-1][0] if previous else ''
            if live['values'][-1][0] >= previous_last:
                data.setdefault('series', {})[kind] = {
                    'url': live['url'],
                    'values': [[d, v] for d, v in live['values']],
                }
                data['verified_on'] = live['retrievedAt'][:10]
                data['method'] = (
                    'Downloaded from the official ISM report 12-month headline history. '
                    'Refresh retries the latest report pages and keeps this snapshot if a download is gated.'
                )
                _write_verified(data, path)
        return live
    except Exception:
        return load_verified(kind, path)
