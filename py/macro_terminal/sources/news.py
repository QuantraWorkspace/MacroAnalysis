"""Free RSS headlines tagged by asset and likely impact (transparent keyword rules).

Optional: with a Gemini key, '--ai' adds a one-line impact note per top headline; without a key the
rule tags are the result. Feeds that fail are reported, not hidden.
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlparse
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
from research_stream import emit as _stream_emit, emit_block as _stream_emit_block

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

ARTICLE_ANALYSIS_SCHEMA = {
    'type': 'object',
    'properties': {
        'affectedAssets': {'type': 'array', 'items': {'type': 'string'}},
        'goldBias': {'type': 'string', 'enum': ['Bullish', 'Bearish', 'Neutral', 'Unclear']},
        'usdBias': {'type': 'string', 'enum': ['Bullish', 'Bearish', 'Neutral', 'Unclear']},
        'horizon': {'type': 'string', 'enum': ['Intraday', '1-5d', '1-4w', 'Structural']},
        'confidence': {'type': 'string', 'enum': ['low', 'medium', 'high']},
        'rationale': {'type': 'string'},
        'marketTransmission': {'type': 'string'},
        'keyTakeaways': {'type': 'array', 'items': {'type': 'string'}},
        'watchNext': {'type': 'string'},
    },
    'required': [
        'affectedAssets', 'goldBias', 'usdBias', 'horizon', 'confidence',
        'rationale', 'marketTransmission', 'keyTakeaways', 'watchNext',
    ],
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


def _parse_json_object(text):
    raw = (text or '').strip()
    if not raw:
        return None
    cleaned = re.sub(r'^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$', r'\1', raw, flags=re.I | re.S).strip()
    if not cleaned.startswith('{'):
        return None
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except (ValueError, TypeError):
        return None


def _parse_impact_json(text):
    obj = _parse_json_object(text)
    return obj if isinstance(obj, dict) and isinstance(obj.get('notes'), list) else None


def _format_backdrop_detail(backdrop):
    if not isinstance(backdrop, dict) or not backdrop:
        return 'No cached macro backdrop yet (scoring from headlines + summaries)'
    bits = []
    if backdrop.get('goldPrice') is not None:
        g1d = backdrop.get('goldChange1d')
        bits.append(f"Gold ${backdrop['goldPrice']}" + (f' ({g1d:+.2f}% 1d)' if isinstance(g1d, (int, float)) else ''))
    if backdrop.get('realYield10y') is not None:
        bits.append(f"10Y Real {backdrop['realYield10y']}%")
    if backdrop.get('fedTarget'):
        bits.append(f"Fed {backdrop['fedTarget']}")
    if backdrop.get('usdSurprise30d') is not None:
        bits.append(f"USD Surprise {backdrop['usdSurprise30d']:+.1f}")
    if backdrop.get('goldBiasV2'):
        bits.append(f"Gold Bias v2: {backdrop['goldBiasV2']}")
    return ' · '.join(bits) if bits else 'Macro backdrop loaded'


def add_ai_notes(payload, generate=None, backdrop=None, cache_path=None, force=False):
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
        _stream_emit('crawl', 'No high/medium macro headlines available to score', level='warn', tag='EMPTY')
        return payload

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec='seconds')
    eff_cache_path, entries, cache_dirty = _load_ai_cache(cache_path=cache_path, now=now)

    uncached = []
    cached_hits = 0
    for item in top:
        if force:
            uncached.append(item)
            continue
        if item.get('aiImpact'):
            cached_hits += 1
            continue
        entry = entries.get(headline_hash(item.get('title', '')))
        if entry:
            _apply_cached_entry(item, entry)
            cached_hits += 1
        else:
            uncached.append(item)

    if force:
        _stream_emit('crawl', f'Selected top {len(top)} macro headlines for fresh AI scoring (--force)', tag='SELECT')
    else:
        _stream_emit(
            'crawl',
            f'Selected top {len(top)} headlines ({len(uncached)} to analyze, {cached_hits} cached)',
            tag='SELECT',
        )

    if uncached:
        listing = '\n'.join(
            f"{n + 1}. [{i.get('impact', 'low').upper()}] ({i.get('source', 'RSS')}) {i.get('title', '')}"
            + (f" [{', '.join(i.get('assets') or [])}]" if i.get('assets') else '')
            for n, i in enumerate(uncached)
        )
        _stream_emit_block('crawl', f'Headlines Queued for AI ({len(uncached)})', listing, tag='QUEUE', collapsed=True)

    if not uncached:
        payload['aiNote'] = 'AI impact lines are model output (Gemini), not advice.'
        _stream_emit('save', f'All {len(top)} selected headlines served from fresh AI cache (24h TTL)', level='ok', tag='CACHE')
        return payload

    macro_backdrop = backdrop if backdrop is not None else load_macro_backdrop()
    _stream_emit('nowcast', 'Injecting live macro & cross-asset backdrop', level='ok', tag='MACRO', detail=_format_backdrop_detail(macro_backdrop))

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

    used_model = ''
    _stream_emit('prompt', f'Scoring {len(uncached)} headline(s) with Intelligent Engine', tag='AI')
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
                raw, used_model, _, _ = generate_content(
                    contents=[{'role': 'user', 'parts': [{'text': prompt}]}],
                    settings=settings,
                    generation_config={
                        'responseMimeType': 'application/json',
                        'responseSchema': NEWS_IMPACT_SCHEMA,
                        'temperature': 0.1,
                        'maxOutputTokens': 1600,
                    },
                    search=False,
                )
                parts = (raw.get('candidates') or [{}])[0].get('content', {}).get('parts', [])
                text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
                if not text:
                    raise ValueError('Intelligent Engine returned empty news impact notes.')
    except ValueError as e:
        payload['aiNote'] = f'AI notes unavailable: {e}'
        _stream_emit('error', f'AI news scoring failed: {e}', level='error', tag='AI')
        return payload

    if text is None:
        payload['aiNote'] = 'AI notes need GEMINI_API_KEY in .env; showing rule tags only.'
        _stream_emit('error', 'No Intelligent Engine API key configured — showing rule tags only', level='warn', tag='KEY')
        return payload

    from claim_check import opinion
    structured = _parse_impact_json(text)
    applied_items = []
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
            applied_items.append((item, tags))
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
                applied_items.append((item, None))
                entries[headline_hash(item.get('title', ''))] = {
                    'cachedAt': now_iso,
                    'aiImpact': item['aiImpact'],
                }
                cache_dirty = True

    if applied_items:
        g_bull = sum(1 for _, t in applied_items if t and t.get('goldBias') == 'Bullish')
        g_bear = sum(1 for _, t in applied_items if t and t.get('goldBias') == 'Bearish')
        u_bull = sum(1 for _, t in applied_items if t and t.get('usdBias') == 'Bullish')
        u_bear = sum(1 for _, t in applied_items if t and t.get('usdBias') == 'Bearish')
        summary_detail = f'Gold: {g_bull} Bull / {g_bear} Bear · USD: {u_bull} Bull / {u_bear} Bear'
        _stream_emit('verify', f'Parsed & verified {len(applied_items)} AI impact note(s)', level='ok', tag='VERIFY', detail=summary_detail)
        breakdown_lines = []
        for idx_n, (item, t) in enumerate(applied_items, 1):
            if t:
                breakdown_lines.append(
                    f"{idx_n}. {item.get('title', '')}\n"
                    f"   Gold: {t['goldBias']} | USD: {t['usdBias']} | {t['horizon']} | {t['confidence']} conf\n"
                    f"   Why: {t['rationale']}"
                )
            else:
                breakdown_lines.append(f"{idx_n}. {item.get('title', '')}\n   Why: {item.get('aiImpact', '')}")
        _stream_emit_block('verify', f'AI Impact Summary ({len(applied_items)} Headlines)', '\n\n'.join(breakdown_lines), tag='VERDICT', collapsed=False)

    if cache_dirty:
        try:
            from live_data import atomic_json
            atomic_json(eff_cache_path, {'version': 1, 'entries': entries})
        except OSError:
            pass

    if used_model:
        payload['aiModel'] = used_model
    payload['aiNote'] = 'AI impact lines are model output (Gemini), not advice.'
    _stream_emit('save', f'Saved {len(applied_items)} AI headline note(s) to local cache', level='ok', tag='SAVE', detail=used_model)
    return payload


def _safe_https_url(url):
    if not isinstance(url, str) or len(url) > 2000:
        return False
    p = urlparse(url)
    return p.scheme == 'https' and bool(p.hostname) and not p.username and not p.password


class _ArticleTextParser(HTMLParser):
    BLOCK = {'p', 'h1', 'h2', 'h3', 'h4', 'li', 'blockquote', 'div', 'article', 'section', 'br'}
    SKIP = {'script', 'style', 'nav', 'header', 'footer', 'aside', 'noscript', 'svg', 'form', 'button', 'select', 'iframe'}
    MAIN = {'article', 'main'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.main_depth = 0
        self.buf = []
        self.paras = []
        self.main_paras = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in self.SKIP:
            self.skip += 1
        else:
            if t in self.MAIN:
                self.main_depth += 1
            if t in self.BLOCK:
                self._flush()

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self.SKIP and self.skip:
            self.skip -= 1
        else:
            if t in self.BLOCK:
                self._flush()
            if t in self.MAIN and self.main_depth:
                self.main_depth -= 1

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def _flush(self):
        text = re.sub(r'\s+', ' ', ''.join(self.buf)).strip()
        self.buf = []
        if len(text) < 28 and not re.search(r'\d', text):
            return
        self.paras.append(text)
        if self.main_depth > 0:
            self.main_paras.append(text)


def _extract_article_text(raw_html, max_chars=4500):
    parser = _ArticleTextParser()
    parser.feed(raw_html or '')
    parser.close()
    parser._flush()
    paras = parser.main_paras if sum(len(p) for p in parser.main_paras) >= 160 else parser.paras
    out, seen, size = [], set(), 0
    for p in paras:
        k = p.lower()
        if k in seen:
            continue
        seen.add(k)
        add = len(p) + (1 if out else 0)
        if size + add > max_chars:
            rem = max_chars - size - (1 if out else 0)
            if rem > 120:
                out.append(p[:max(1, rem - 3)].rsplit(' ', 1)[0].rstrip(' ,;:') + '...')
            break
        out.append(p)
        size += add
    return '\n'.join(out)


def analyze_article(article, generate=None, backdrop=None, cache_path=None, fetch_html=None):
    """Deep-fetch a single news article (with RSS fallback) and stream a focused Gold/USD macro analysis."""
    if not isinstance(article, dict) or not str(article.get('title') or '').strip():
        return {'error': 'Article headline is required.'}

    title = str(article.get('title') or '').strip()
    link = str(article.get('link') or '').strip()
    summary = str(article.get('summary') or '').strip()
    source = str(article.get('source') or 'RSS').strip()
    published = str(article.get('published') or '').strip()
    assets = [str(a).strip() for a in (article.get('assets') or []) if str(a).strip()]

    _stream_emit(
        'indicators',
        f'Target headline: {title}',
        level='ok',
        tag='NEWS',
        detail=f"{source}" + (f" · {published[:10]}" if published else '') + (f" · {', '.join(assets)}" if assets else ''),
    )

    from http_util import http_get

    article_body = ''
    used_full_text = False
    if link and _safe_https_url(link):
        _stream_emit('crawl', f'Fetching full article from {source}', tag='GET', detail=link)
        try:
            raw_html = fetch_html(link) if fetch_html is not None else http_get(link, timeout=15, browser=True)
            extracted = _extract_article_text(raw_html or '', max_chars=4500)
            if len(extracted) >= 120:
                article_body = extracted
                used_full_text = True
                _stream_emit('crawl', f'Extracted full article text ({len(article_body):,} chars)', level='ok', tag='READ', detail=link)
                _stream_emit_block('crawl', f'Article Content · {source}', article_body, tag='ARTICLE', detail=link, collapsed=True)
            else:
                _stream_emit('crawl', 'Article body is paywalled or too short — using RSS headline + summary', level='warn', tag='FALLBACK')
        except Exception as e:
            _stream_emit('crawl', f'Could not fetch full article ({type(e).__name__}) — using RSS headline + summary', level='warn', tag='FALLBACK')
    else:
        _stream_emit('crawl', 'No HTTPS article URL — analyzing RSS headline + summary', level='info', tag='RSS')

    macro_backdrop = backdrop if backdrop is not None else load_macro_backdrop()
    _stream_emit('nowcast', 'Injecting live macro & cross-asset backdrop', level='ok', tag='MACRO', detail=_format_backdrop_detail(macro_backdrop))

    request_data = {
        'macroBackdrop': macro_backdrop,
        'article': {
            'title': title,
            'source': source,
            'published': published,
            'assets': assets,
            'summary': summary,
            'fullText': article_body or None,
        },
    }
    prompt = (
        'You are an institutional macro FX & Gold (XAU/USD) news desk analyst. '
        'Analyze this news story using the article text/summary and live macroBackdrop. '
        'Return JSON matching ARTICLE_ANALYSIS_SCHEMA with: affectedAssets, goldBias, usdBias, horizon, confidence, '
        'rationale (2 concise sentences explaining why it moves Gold/USD), '
        'marketTransmission (how it flows through Fed policy, real yields, DXY, or risk sentiment), '
        'keyTakeaways (3 concise bullet strings grounded in the text), and watchNext (1 concrete confirmation trigger). '
        'Say "Unclear" if evidence is insufficient; never invent numbers or give investment advice.\n'
        + json.dumps(request_data, ensure_ascii=False)
    )

    used_model = ''
    _stream_emit('prompt', 'Streaming deep Gold/USD news analysis from Intelligent Engine', tag='AI')
    try:
        if generate is not None:
            text = generate(prompt, 1200)
        else:
            from forecast import config as forecast_config
            from llm_client import generate_content, has_any_key
            settings = forecast_config()
            if not has_any_key(settings):
                return {'error': 'Configure an Intelligent Engine API key in .env or settings.'}
            raw, used_model, _, _ = generate_content(
                contents=[{'role': 'user', 'parts': [{'text': prompt}]}],
                settings=settings,
                generation_config={
                    'responseMimeType': 'application/json',
                    'responseSchema': ARTICLE_ANALYSIS_SCHEMA,
                    'temperature': 0.15,
                    'maxOutputTokens': 1400,
                },
                search=False,
            )
            parts = (raw.get('candidates') or [{}])[0].get('content', {}).get('parts', [])
            text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
            if not text:
                raise ValueError('Intelligent Engine returned empty article analysis.')
    except ValueError as e:
        _stream_emit('error', f'Article analysis failed: {e}', level='error', tag='AI')
        return {'error': str(e)}

    parsed = _parse_json_object(text)
    if not parsed:
        _stream_emit('error', 'Could not parse structured AI article analysis', level='error', tag='PARSE')
        return {'error': 'Intelligent Engine returned malformed article analysis.'}

    from claim_check import opinion
    tags = {
        'affectedAssets': [str(a).strip() for a in (parsed.get('affectedAssets') or assets) if str(a).strip()],
        'goldBias': str(parsed.get('goldBias') or 'Unclear'),
        'usdBias': str(parsed.get('usdBias') or 'Unclear'),
        'horizon': str(parsed.get('horizon') or '1-5d'),
        'confidence': str(parsed.get('confidence') or 'low'),
        'rationale': str(parsed.get('rationale') or '').strip(),
    }
    rationale = tags['rationale'] or f"Gold: {tags['goldBias']}, USD: {tags['usdBias']} ({tags['horizon']})"
    takeaways = [str(t).strip() for t in (parsed.get('keyTakeaways') or []) if str(t).strip()][:5]
    transmission = str(parsed.get('marketTransmission') or '').strip()
    watch_next = str(parsed.get('watchNext') or '').strip()
    check = opinion(rationale)

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec='seconds')
    eff_cache_path, entries, _ = _load_ai_cache(cache_path=cache_path, now=now)
    entries[headline_hash(title)] = {
        'cachedAt': now_iso,
        'aiImpact': rationale,
        'aiImpactTags': tags,
    }
    try:
        from live_data import atomic_json
        atomic_json(eff_cache_path, {'version': 1, 'entries': entries})
    except OSError:
        pass

    verdict_lines = [
        f"Gold Bias: {tags['goldBias']}  |  USD Bias: {tags['usdBias']}  |  Horizon: {tags['horizon']}  |  Confidence: {tags['confidence']}",
        f"Assets: {', '.join(tags['affectedAssets']) or 'n/a'}",
        '',
        f'Why: {rationale}',
    ]
    if transmission:
        verdict_lines.extend(['', f'Transmission: {transmission}'])
    if takeaways:
        verdict_lines.extend(['', 'Key Takeaways:'] + [f'• {t}' for t in takeaways])
    if watch_next:
        verdict_lines.extend(['', f'Watch Next: {watch_next}'])

    _stream_emit(
        'verify',
        f"Gold: {tags['goldBias']} · USD: {tags['usdBias']} ({tags['horizon']}, {tags['confidence']} conf)",
        level='ok',
        tag='VERDICT',
    )
    _stream_emit_block('verify', 'AI News Desk Verdict', '\n'.join(verdict_lines), tag='VERDICT', collapsed=False)
    _stream_emit('save', 'Saved upgraded AI impact tags to Markets & News feed', level='ok', tag='SAVE', detail=used_model)

    return {
        'article': {
            'title': title,
            'link': link,
            'source': source,
            'published': published,
            'usedFullText': used_full_text,
            'crawledChars': len(article_body),
        },
        'analysis': {
            **tags,
            'rationale': rationale,
            'marketTransmission': transmission,
            'keyTakeaways': takeaways,
            'watchNext': watch_next,
            'aiImpact': rationale,
            'aiImpactTags': tags,
            'aiImpactCheck': check,
        },
        'model': used_model,
        'cachedAt': now_iso,
    }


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
    _stream_emit('indicators', f'Refreshing {len(NEWS_FEEDS)} free macro & FX RSS feeds', tag='RSS')
    for feed in NEWS_FEEDS:
        try:
            text = http_get(feed['url'], timeout=15, browser=True) if feed.get('browser') else _get(feed['url'], timeout=15)
            rows = parse_feed(text, feed)
            got.append((feed, rows))
            _stream_emit('indicators', f"{feed['name']}: {len(rows)} headline(s)", level='ok', tag='FEED')
        except Exception as e:
            err = feed_error(e)
            errors[feed['id']] = err
            _stream_emit('indicators', f"{feed['name']} unavailable: {err}", level='warn', tag='FEED')
    return build(got, errors)


if __name__ == '__main__':
    if '--article' in sys.argv:
        try:
            raw = sys.stdin.read() if not sys.stdin.isatty() else ''
            data = json.loads(raw) if raw.strip() else {}
            if isinstance(data, dict):
                data.pop('_streamId', None)
            print(json.dumps(analyze_article(data), allow_nan=False))
        except Exception as error:
            print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Article analysis unavailable.'}))
    else:
        from feed_cache import cached_or_fetch
        payload = cached_or_fetch('news', fetch_all, NEWS_TTL_MIN / 60, '--refresh' in sys.argv)
        if not payload.get('error'):
            if '--ai' in sys.argv:
                feeds = payload.get('feeds') or []
                ok_feeds = sum(1 for f in feeds if f.get('ok'))
                _stream_emit(
                    'indicators',
                    f"Loaded {len(payload.get('items') or [])} deduplicated headlines from {ok_feeds}/{len(feeds)} live RSS feeds",
                    level='ok',
                    tag='FEEDS',
                )
            payload = hydrate_cached_ai_notes(payload)
            if '--ai' in sys.argv:
                payload = add_ai_notes(payload, force='--force' in sys.argv)
        print(json.dumps(payload, allow_nan=False))
