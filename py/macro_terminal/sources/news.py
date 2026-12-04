"""Free RSS headlines tagged by asset and likely impact (transparent keyword rules).

Optional: with a Gemini key, '--ai' adds a one-line impact note per top headline; without a key the
rule tags are the result. Feeds that fail are reported, not hidden.
"""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import json
import re
import sys
import xml.etree.ElementTree as ET

from config import NEWS_PER_FEED_MAX, NEWS_UNAVAILABLE, NEWS_ASSET_RULES, NEWS_FEEDS, NEWS_HIGH_IMPACT, NEWS_MAX_ITEMS, NEWS_MEDIUM_IMPACT, NEWS_TTL_MIN

ASSET_RE = {k: re.compile(v, re.I) for k, v in NEWS_ASSET_RULES.items()}
HIGH_RE, MED_RE = re.compile(NEWS_HIGH_IMPACT, re.I), re.compile(NEWS_MEDIUM_IMPACT, re.I)


def _text(node, *names):
    for n in names:
        el = node.find(n)
        if el is not None and (el.text or el.get('href')):
            return (el.text or el.get('href') or '').strip()
    return ''


def parse_feed(xml_text, feed):
    root = ET.fromstring(xml_text.encode('utf-8') if isinstance(xml_text, str) else xml_text)
    atom = '{http://www.w3.org/2005/Atom}'
    items = root.findall('.//item') or root.findall(f'.//{atom}entry')
    out = []
    for it in items:
        title = html.unescape(re.sub(r'<[^>]+>', '', _text(it, 'title', f'{atom}title')))
        link = _text(it, 'link', f'{atom}link')
        if not link:
            el = it.find(f'{atom}link')
            link = el.get('href') if el is not None else ''
        when = _text(it, 'pubDate', f'{atom}updated', f'{atom}published', '{http://purl.org/dc/elements/1.1/}date')
        try:
            iso = parsedate_to_datetime(when).astimezone(timezone.utc).isoformat(timespec='seconds')
        except (TypeError, ValueError):
            try:
                iso = datetime.fromisoformat(when.replace('Z', '+00:00')).astimezone(timezone.utc).isoformat(timespec='seconds')
            except ValueError:
                iso = None
        if title:
            out.append(dict(title=title, link=link, published=iso, source=feed['name'], feed=feed['id']))
    return out


def tag(item, bank=False):
    t = item['title']
    assets = [k for k, rx in ASSET_RE.items() if rx.search(t)]
    if bank and not assets:
        assets = {'fed': ['USD'], 'ecb': ['EUR'], 'boe': ['GBP']}.get(item['feed'], [])
    impact = 'high' if HIGH_RE.search(t) else 'medium' if (MED_RE.search(t) or bank) else 'low'
    return {**item, 'assets': assets, 'impact': impact, 'rule': 'keyword rules'}


def build(feeds_items, errors):
    seen, items = set(), []
    for feed, rows in feeds_items:
        rows = sorted(rows, key=lambda r: r.get('published') or '', reverse=True)[:NEWS_PER_FEED_MAX]  # no single feed floods the list
        for r in rows:
            key = r['title'].lower()
            if key in seen:
                continue
            seen.add(key)
            items.append(tag(r, feed.get('bank', False)))
    items.sort(key=lambda r: r['published'] or '', reverse=True)
    return dict(builtAt=datetime.now(timezone.utc).isoformat(timespec='seconds'), items=items[:NEWS_MAX_ITEMS],
                feeds=[dict(id=f['id'], name=f['name'], url=f['url'], ok=f['id'] not in errors, error=errors.get(f['id'])) for f in NEWS_FEEDS]
                + [dict(id=f['id'], name=f['name'], url=f['url'], ok=False, error=f['reason']) for f in NEWS_UNAVAILABLE])


def add_ai_notes(payload, generate=None):
    from gemini import generate_text
    generate = generate or generate_text
    top = [i for i in payload['items'] if i['impact'] != 'low'][:8]
    if not top:
        return payload
    prompt = ('For each numbered headline give one short line: likely market impact for gold and FX (no advice, say "unclear" if unsure).\n'
              + '\n'.join(f'{n + 1}. {i["title"]}' for n, i in enumerate(top)))
    try:
        text = generate(prompt, 500)
    except ValueError as e:
        payload['aiNote'] = f'AI notes unavailable: {e}'
        return payload
    if text is None:
        payload['aiNote'] = 'AI notes need GEMINI_API_KEY in .env; showing rule tags only.'
        return payload
    lines = {int(m.group(1)): m.group(2).strip() for m in re.finditer(r'^\s*(\d+)[.)]\s*(.+)$', text, re.M)}
    for n, i in enumerate(top):
        if lines.get(n + 1):
            from claim_check import opinion
            i['aiImpact'] = lines[n + 1]
            i['aiImpactCheck'] = opinion(lines[n + 1])
    payload['aiNote'] = 'AI impact lines are model output (Gemini), not advice.'
    return payload


def feed_error(e):
    """Short, honest reason for a failed feed (HTTP status, DNS/connection block, or parse error)."""
    from urllib.error import HTTPError, URLError
    if isinstance(e, HTTPError):
        return f'HTTP {e.code}' + (' (rate-limited; retried next refresh)' if e.code == 429 else '')
    if isinstance(e, URLError):
        return f'connection failed ({e.reason}); the host may be blocked by this network or DNS filter'
    return str(e) if isinstance(e, ValueError) else 'feed unavailable'


def fetch_all():
    from fx_scorecards import _get
    from http_util import http_get
    got, errors = [], {}
    for feed in NEWS_FEEDS:
        try:
            text = http_get(feed['url'], timeout=15, browser=True) if feed.get('browser') else _get(feed['url'], timeout=15)
            got.append((feed, parse_feed(text, feed)))
        except Exception as e:
            errors[feed['id']] = feed_error(e)
    return build(got, errors)


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    payload = cached_or_fetch('news', fetch_all, NEWS_TTL_MIN / 60, '--refresh' in sys.argv)
    if '--ai' in sys.argv and not payload.get('error'):
        payload = add_ai_notes(payload)
    print(json.dumps(payload, allow_nan=False))
