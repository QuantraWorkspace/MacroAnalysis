"""Free RSS headlines tagged by asset and likely impact (transparent keyword rules).

Optional: with a Gemini key, '--ai' adds a one-line impact note per top headline; without a key the
rule tags are the result. Feeds that fail are reported, not hidden.
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import html
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from config import (
    NEWS_AI_CACHE_FILE,
    NEWS_AI_CACHE_TTL_H,
    NEWS_ASSET_RULES,
    NEWS_FEEDS,
    NEWS_HIGH_IMPACT,
    NEWS_MAX_ITEMS,
    NEWS_MEDIUM_IMPACT,
    NEWS_PER_FEED_MAX,
    NEWS_TTL_MIN,
    NEWS_UNAVAILABLE,
)

ASSET_RE = {k: re.compile(v, re.I) for k, v in NEWS_ASSET_RULES.items()}
HIGH_RE, MED_RE = re.compile(NEWS_HIGH_IMPACT, re.I), re.compile(NEWS_MEDIUM_IMPACT, re.I)
XAU_G10 = {'XAU', 'USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF', 'NZD'}
IMPACT_RANK = {'high': 2, 'medium': 1, 'low': 0}
STOP_WORDS = {'the', 'a', 'an', 'as', 'in', 'on', 'of', 'to', 'for', 'with', 'after', 'amid', 'by'}
AI_NOTE_MAX_SLOTS = 10

NEWS_IMPACT_SCHEMA = {
    'type': 'object',
    'properties': {
        'notes': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'index': {'type': 'integer'},
                    'affectedAssets': {'type': 'array', 'items': {'type': 'string'}},
                    'goldBias': {'type': 'string', 'enum': ['Bullish', 'Bearish', 'Neutral', 'Unclear']},
                    'usdBias': {'type': 'string', 'enum': ['Bullish', 'Bearish', 'Neutral', 'Unclear']},
                    'horizon': {'type': 'string', 'enum': ['Intraday', '1-5d', '1-4w', 'Structural']},
                    'confidence': {'type': 'string', 'enum': ['low', 'medium', 'high']},
                    'rationale': {'type': 'string'},
                },
                'required': ['index', 'affectedAssets', 'goldBias', 'usdBias', 'horizon', 'confidence', 'rationale'],
            },
        },
    },
    'required': ['notes'],
}


def _text(node, *names):
    for n in names:
        el = node.find(n)
        if el is None:
            continue
        txt = ''.join(el.itertext()).strip()
        if txt or el.get('href'):
            return txt or (el.get('href') or '').strip()
    return ''


def _clean_text(raw, limit=None):
    if not raw:
        return ''
    text = html.unescape(raw)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text)
    text = re.sub(r'\s+', ' ', text).strip()
    if limit is not None and len(text) > limit:
        text = text[:limit].rstrip()
    return text


def normalize_headline(title):
    s = str(title or '').strip()
    s = re.sub(r'\s+(?:-|\|)\s+[^-|]+$', '', s)
    s = re.sub(r'[^\w\s]', ' ', s.lower())
    tokens = [tok for tok in s.split() if tok not in STOP_WORDS]
    return ' '.join(tokens)


def is_near_duplicate(title_a, title_b, threshold=0.70):
    raw_a = str(title_a or '').strip().lower()
    raw_b = str(title_b or '').strip().lower()
    if not raw_a or not raw_b:
        return False
    if raw_a == raw_b:
        return True
    na = normalize_headline(title_a)
    nb = normalize_headline(title_b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    tokens_a = set(na.split())
    tokens_b = set(nb.split())
    inter = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(inter) >= 3 and bool(union) and (len(inter) / len(union)) >= threshold


def headline_hash(title):
    return sha256(normalize_headline(title).encode('utf-8')).hexdigest()[:24]


def parse_feed(xml_text, feed):
    root = ET.fromstring(xml_text.encode('utf-8') if isinstance(xml_text, str) else xml_text)
    atom = '{http://www.w3.org/2005/Atom}'
    content_ns = '{http://purl.org/rss/1.0/modules/content/}'
    items = root.findall('.//item') or root.findall(f'.//{atom}entry')
    out = []
    for it in items:
        title = _clean_text(_text(it, 'title', f'{atom}title'))
        summary = _clean_text(
            _text(it, 'description', f'{atom}summary', f'{atom}content', f'{content_ns}encoded'),
            limit=400,
        )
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
            out.append(dict(title=title, summary=summary, link=link, published=iso, source=feed['name'], feed=feed['id']))
    return out


def tag(item, bank=False):
    t = f"{item.get('title', '')} {item.get('summary', '')}".strip()
    assets = [k for k, rx in ASSET_RE.items() if rx.search(t)]
    if bank and not assets:
        assets = {'fed': ['USD'], 'ecb': ['EUR'], 'boe': ['GBP'], 'snb': ['CHF'], 'boj': ['JPY'], 'boc': ['CAD']}.get(item.get('feed'), [])
    impact = 'high' if HIGH_RE.search(t) else 'medium' if (MED_RE.search(t) or bank) else 'low'
    return {**item, 'assets': assets, 'impact': impact, 'rule': 'keyword rules'}


def _priority_key(item):
    assets = set(item.get('assets') or [])
    has_xau = 1 if 'XAU' in assets else 0
    has_g10 = 1 if (assets & XAU_G10) else 0
    imp = IMPACT_RANK.get(item.get('impact', 'low'), 0)
    pub = item.get('published') or ''
    return (has_xau, has_g10, imp, pub)


def build(feeds_items, errors, cache_path=None):
    items, ranks = [], []
    for feed, rows in feeds_items:
        is_bank = bool(feed.get('bank', False))
        rows = sorted(rows, key=lambda r: r.get('published') or '', reverse=True)[:NEWS_PER_FEED_MAX]  # no single feed floods the list
        for r in rows:
            tagged = tag(r, is_bank)
            rank = (1 if is_bank else 0, len(tagged.get('summary') or ''))
            dup_idx = next((idx for idx, existing in enumerate(items) if is_near_duplicate(existing.get('title'), tagged.get('title'))), None)
            if dup_idx is not None:
                if rank > ranks[dup_idx]:
                    items[dup_idx] = tagged
                    ranks[dup_idx] = rank
                continue
            items.append(tagged)
            ranks.append(rank)
    if len(items) > NEWS_MAX_ITEMS:
        items = sorted(items, key=_priority_key, reverse=True)[:NEWS_MAX_ITEMS]
    items.sort(key=lambda r: r.get('published') or '', reverse=True)
    payload = dict(
        builtAt=datetime.now(timezone.utc).isoformat(timespec='seconds'),
        items=items,
        feeds=[dict(id=f['id'], name=f['name'], url=f['url'], ok=f['id'] not in errors, error=errors.get(f['id'])) for f in NEWS_FEEDS]
        + [dict(id=f['id'], name=f['name'], url=f['url'], ok=False, error=f['reason']) for f in NEWS_UNAVAILABLE],
    )
    return hydrate_cached_ai_notes(payload, cache_path=cache_path)


def load_macro_backdrop():
    from feed_cache import load
    backdrop = {}

    try:
        ca = load('cross-asset')
        p = (ca or {}).get('payload') or {}
        gold = p.get('gold') or {}
        if gold.get('available') and gold.get('value') is not None:
            backdrop['goldPrice'] = gold['value']
        chg = gold.get('changes') or {}
        if chg.get('1d') is not None:
            backdrop['goldChange1d'] = chg['1d']
        if chg.get('1w') is not None:
            backdrop['goldChange1w'] = chg['1w']
        by_id = {a.get('id'): a for a in (p.get('assets') or []) if isinstance(a, dict)}
        real10 = by_id.get('real10') or {}
        if real10.get('available') and real10.get('value') is not None:
            backdrop['realYield10y'] = real10['value']
        dollar = by_id.get('dollar') or {}
        if dollar.get('available') and (dollar.get('changes') or {}).get('1d') is not None:
            backdrop['broadUsd1d'] = dollar['changes']['1d']
    except Exception:
        pass

    try:
        fd = load('fed')
        pol = ((fd or {}).get('payload') or {}).get('policy') or {}
        if pol.get('available') and pol.get('lower') is not None and pol.get('upper') is not None:
            backdrop['fedTarget'] = f"{pol['lower']:.2f}%-{pol['upper']:.2f}%"
    except Exception:
        pass

    try:
        sp = load('surprises')
        usd_30d = ((((sp or {}).get('payload') or {}).get('currencies') or {}).get('USD') or {}).get('30d') or {}
        if usd_30d.get('index') is not None:
            backdrop['usdSurprise30d'] = usd_30d['index']
    except Exception:
        pass

    try:
        gb = load('gold-bias-v2')
        gp = (gb or {}).get('payload') or {}
        cur = (gp.get('current') or {}).get('V2_COMPOSITE_LS') or {}
        net = cur.get('net')
        dec = (gp.get('decision') or {}).get('live')
        if net is not None:
            lbl = 'Bullish' if net > 0 else 'Bearish' if net < 0 else 'Neutral'
            backdrop['goldBiasV2'] = f'{lbl} (net={net}, live={dec})' if dec else f'{lbl} (net={net})'
        elif gp.get('label') or gp.get('bias'):
            backdrop['goldBiasV2'] = gp.get('label') or gp.get('bias')
    except Exception:
        pass

    return backdrop


def _load_ai_cache(cache_path=None, now=None):
    path = Path(cache_path) if cache_path is not None else Path(NEWS_AI_CACHE_FILE)
    now = now or datetime.now(timezone.utc)
    if not path.exists():
        return path, {}, False
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        entries = raw.get('entries') if isinstance(raw, dict) else {}
        if not isinstance(entries, dict):
            return path, {}, False
    except (OSError, ValueError):
        return path, {}, False

    cutoff = now - timedelta(hours=NEWS_AI_CACHE_TTL_H)
    fresh = {}
    pruned = False
    for h, entry in entries.items():
        if not isinstance(entry, dict) or not entry.get('aiImpact'):
            pruned = True
            continue
        try:
            dt = datetime.fromisoformat(str(entry.get('cachedAt', '')))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt >= cutoff and dt <= now + timedelta(minutes=5):
                fresh[h] = entry
            else:
                pruned = True
        except (TypeError, ValueError):
            pruned = True
    return path, fresh, pruned


def _apply_cached_entry(item, entry):
    from claim_check import opinion
    item['aiImpact'] = entry['aiImpact']
    if isinstance(entry.get('aiImpactTags'), dict):
        item['aiImpactTags'] = entry['aiImpactTags']
    item['aiImpactCheck'] = opinion(entry['aiImpact'])


def hydrate_cached_ai_notes(payload, cache_path=None, now=None):
    if not isinstance(payload, dict) or not isinstance(payload.get('items'), list):
        return payload
    _, entries, _ = _load_ai_cache(cache_path=cache_path, now=now)
    if not entries:
        return payload
    for item in payload['items']:
        if not isinstance(item, dict) or item.get('aiImpact'):
            continue
        entry = entries.get(headline_hash(item.get('title', '')))
        if entry:
            _apply_cached_entry(item, entry)
    return payload


def _parse_impact_json(text):
    raw = (text or '').strip()
    if not raw:
        return None
    cleaned = re.sub(r'^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$', r'\1', raw, flags=re.I | re.S).strip()
    if not cleaned.startswith('{'):
        return None
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) and isinstance(obj.get('notes'), list) else None
    except (ValueError, TypeError):
        return None


def add_ai_notes(payload, generate=None, backdrop=None, cache_path=None):
    items = payload.get('items') or []
    non_low = [i for i in items if i.get('impact') != 'low']
    top = sorted(non_low, key=_priority_key, reverse=True)
    if len(top) < 8:
        seen_ids = {id(i) for i in top}
        extra = sorted(
            [i for i in items if id(i) not in seen_ids and (set(i.get('assets') or []) & XAU_G10)],
            key=_priority_key,
            reverse=True,
        )
        top = (top + extra)[:AI_NOTE_MAX_SLOTS]
    else:
        top = top[:AI_NOTE_MAX_SLOTS]
    if not top:
        return payload

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec='seconds')
    eff_cache_path, entries, cache_dirty = _load_ai_cache(cache_path=cache_path, now=now)

    uncached = []
    for item in top:
        if item.get('aiImpact'):
            continue
        entry = entries.get(headline_hash(item.get('title', '')))
        if entry:
            _apply_cached_entry(item, entry)
        else:
            uncached.append(item)

    if not uncached:
        payload['aiNote'] = 'AI impact lines are model output (Gemini), not advice.'
        return payload

    macro_backdrop = backdrop if backdrop is not None else load_macro_backdrop()
    request_data = {
        'macroBackdrop': macro_backdrop,
        'headlines': [
            {
                'index': n + 1,
                'title': i.get('title', ''),
                'summary': i.get('summary', ''),
                'source': i.get('source', ''),
                'published': i.get('published', ''),
                'assets': i.get('assets') or [],
            }
            for n, i in enumerate(uncached)
        ],
    }
    prompt = (
        'Analyze each numbered macro/market headline using its summary, source, timestamp, and macroBackdrop. '
        'Return JSON matching NEWS_IMPACT_SCHEMA with a "notes" array of '
        '{index, affectedAssets, goldBias, usdBias, horizon, confidence, rationale}. '
        'Say "Unclear" if unsure; do not give investment advice.\n'
        + json.dumps(request_data, ensure_ascii=False)
    )

    try:
        if generate is not None:
            text = generate(prompt, 900)
        else:
            from forecast import config as forecast_config
            from llm_client import generate_content, has_any_key
            settings = forecast_config()
            if not has_any_key(settings):
                text = None
            else:
                raw, _, _, _ = generate_content(
                    contents=[{'role': 'user', 'parts': [{'text': prompt}]}],
                    settings=settings,
                    generation_config={
                        'responseMimeType': 'application/json',
                        'responseSchema': NEWS_IMPACT_SCHEMA,
                        'temperature': 0.1,
                        'maxOutputTokens': 1200,
                    },
                    search=False,
                )
                parts = (raw.get('candidates') or [{}])[0].get('content', {}).get('parts', [])
                text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
                if not text:
                    raise ValueError('Intelligent Engine returned empty news impact notes.')
    except ValueError as e:
        payload['aiNote'] = f'AI notes unavailable: {e}'
        return payload

    if text is None:
        payload['aiNote'] = 'AI notes need GEMINI_API_KEY in .env; showing rule tags only.'
        return payload

    from claim_check import opinion
    structured = _parse_impact_json(text)
    if structured is not None:
        for note in structured['notes']:
            if not isinstance(note, dict):
                continue
            try:
                idx = int(note.get('index'))
            except (TypeError, ValueError):
                continue
            if not 1 <= idx <= len(uncached):
                continue
            item = uncached[idx - 1]
            tags = {
                'affectedAssets': [str(a).strip() for a in (note.get('affectedAssets') or []) if str(a).strip()],
                'goldBias': str(note.get('goldBias') or 'Unclear'),
                'usdBias': str(note.get('usdBias') or 'Unclear'),
                'horizon': str(note.get('horizon') or '1-5d'),
                'confidence': str(note.get('confidence') or 'low'),
                'rationale': str(note.get('rationale') or '').strip(),
            }
            rationale = tags['rationale'] or f"Gold: {tags['goldBias']}, USD: {tags['usdBias']} ({tags['horizon']})"
            item['aiImpactTags'] = tags
            item['aiImpact'] = rationale
            item['aiImpactCheck'] = opinion(rationale)
            entries[headline_hash(item.get('title', ''))] = {
                'cachedAt': now_iso,
                'aiImpact': rationale,
                'aiImpactTags': tags,
            }
            cache_dirty = True
    else:
        lines = {int(m.group(1)): m.group(2).strip() for m in re.finditer(r'^\s*(\d+)[.)]\s*(.+)$', text, re.M)}
        for n, item in enumerate(uncached):
            if lines.get(n + 1):
                item['aiImpact'] = lines[n + 1]
                item['aiImpactCheck'] = opinion(lines[n + 1])
                entries[headline_hash(item.get('title', ''))] = {
                    'cachedAt': now_iso,
                    'aiImpact': item['aiImpact'],
                }
                cache_dirty = True

    if cache_dirty:
        try:
            from live_data import atomic_json
            atomic_json(eff_cache_path, {'version': 1, 'entries': entries})
        except OSError:
            pass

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
    if not payload.get('error'):
        payload = hydrate_cached_ai_notes(payload)
        if '--ai' in sys.argv:
            payload = add_ai_notes(payload)
    print(json.dumps(payload, allow_nan=False))
