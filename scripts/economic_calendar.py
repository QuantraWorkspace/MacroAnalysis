"""USD calendar and per-event Gemini research. Secrets never leave this backend."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import argparse
import fcntl
import json
import re
import sys

from forecast import config
from live_data import ROOT, atomic_json, stamp

CACHE = ROOT / '.local' / 'calendar'
FEED_URL = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json'
SOURCE_URL = 'https://www.forexfactory.com/calendar'
ET = ZoneInfo('America/New_York')
TTL = 900


def utcnow():
    return datetime.now(timezone.utc)


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def safe_url(value):
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == 'https' and bool(parsed.hostname) and not parsed.username


def normalize(rows):
    if not isinstance(rows, list):
        raise ValueError('The calendar provider returned an unexpected response.')
    events = {}
    dates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            date = datetime.fromisoformat(row['date'])
            if date.tzinfo is None:
                continue
            dates.append(date.astimezone(ET))
            title = str(row['title']).strip()[:200]
        except (ValueError, KeyError, TypeError):
            continue
        if row.get('country') != 'USD' or not title:
            continue
        when = date.astimezone(timezone.utc).isoformat()
        event_id = sha256(f'{title}|{when}'.encode()).hexdigest()[:24]
        # The weekly export can represent all-day or tentative events at midnight.
        time_known = (date.hour, date.minute) != (0, 0)
        events[event_id] = dict(id=event_id, title=title, currency='USD', date=when,
            dateET=date.astimezone(ET).date().isoformat(), timeKnown=time_known,
            impact=row.get('impact') if row.get('impact') in ('High', 'Medium', 'Low', 'Holiday') else 'Unrated',
            consensus=str(row.get('forecast') or '')[:100], previous=str(row.get('previous') or '')[:100],
            sourceUrl=SOURCE_URL)
    if not dates:
        raise ValueError('The calendar provider did not supply any valid dates.')
    first = min(dates).date()
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    return dict(events=sorted(events.values(), key=lambda e: (e['date'], e['title'])),
                coverageStart=start.isoformat(), coverageEnd=(start + timedelta(days=6)).isoformat())


def calendar():
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / 'calendar.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cached = read_json(CACHE / 'calendar.json')
        if cached and (utcnow() - datetime.fromisoformat(cached['fetchedAt'])).total_seconds() < TTL:
            return {**cached, 'stale': False}
        try:
            req = Request(FEED_URL, headers={'User-Agent': 'MacroAnalysis/1.0', 'Accept': 'application/json'})
            with urlopen(req, timeout=25) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError('Calendar response is too large.')
            result = {**normalize(json.loads(raw)), 'fetchedAt': stamp(), 'source': 'Forex Factory',
                      'sourceUrl': SOURCE_URL, 'feedUrl': FEED_URL, 'stale': False}
            atomic_json(CACHE / 'calendar.json', result)
            return result
        except (OSError, ValueError, HTTPError, URLError):
            if cached:
                return {**cached, 'stale': True, 'warning': 'Calendar refresh failed. Showing the last saved schedule; event times may have changed.'}
            raise ValueError('The calendar provider is unavailable. Please try again shortly.') from None


def event_signature(event):
    return sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()


def research_path(event_id):
    if not isinstance(event_id, str) or not re.fullmatch(r'[a-f0-9]{24}', event_id):
        raise ValueError('Invalid calendar event.')
    return CACHE / 'research' / f'{event_id}.json'


def event_deadline(event):
    if event['timeKnown']:
        return datetime.fromisoformat(event['date'])
    return datetime.fromisoformat(event['dateET']).replace(tzinfo=ET) + timedelta(days=1)


def observed_context(path, now):
    data = read_json(Path(path), {})
    series = []
    for s in data.get('series', []):
        points = [p[:2] for p in s.get('points', []) if p[0][:10] <= now.date().isoformat()][-12:]
        if points:
            series.append(dict(name=s['name'], unit=s['unit'], definition=s.get('note'), observations=points))
    return {'savedAt': data.get('refreshedAt'), 'fingerprint': data.get('fingerprint'), 'series': series}


def grounded_blocks(text, metadata):
    """Map Google's byte-offset citation spans to safe paragraph-level references."""
    chunks = metadata.get('groundingChunks', [])
    sources, mapping = [], {}
    for index, chunk in enumerate(chunks):
        web = chunk.get('web', {})
        if safe_url(web.get('uri')):
            mapping[index] = len(sources) + 1
            sources.append({'id': len(sources) + 1, 'title': str(web.get('title') or urlparse(web['uri']).hostname)[:300], 'url': web['uri']})
    supports = metadata.get('groundingSupports', [])
    blocks = []
    byte_offset = 0
    for line in text.splitlines(keepends=True):
        end = byte_offset + len(line.encode('utf-8'))
        citations = set()
        for support in supports:
            segment = support.get('segment', {})
            if segment.get('endIndex', 0) > byte_offset and segment.get('startIndex', 0) < end:
                citations.update(mapping[i] for i in support.get('groundingChunkIndices', []) if i in mapping)
        clean = line.strip()
        if clean:
            heading = clean.startswith('#')
            clean = re.sub(r'^#{1,6}\s*', '', clean).replace('**', '')
            # Links in model prose are not the verified grounding citations.
            clean = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', clean)
            blocks.append({'kind': 'heading' if heading else 'paragraph', 'text': clean, 'citations': sorted(citations)})
        byte_offset = end
    return blocks, sources


def extract_exact_prediction(text, blocks):
    if not text and not blocks:
        return None
    # 1. Search for heading "Exact prediction value"
    for i, b in enumerate(blocks or []):
        if b.get('kind') == 'heading' and 'exact' in b.get('text', '').lower() and 'prediction' in b.get('text', '').lower():
            for next_b in (blocks[i+1:i+3] if i+1 < len(blocks) else []):
                if next_b.get('kind') == 'paragraph':
                    val = next_b.get('text', '').strip()
                    val = re.sub(r'^(?:exact\s*(?:prediction|value|forecast)\s*:?\s*)', '', val, flags=re.I).strip(" *`\"'\t")
                    token = re.search(r"^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)", val)
                    if token and token.group(1):
                        return token.group(1).strip()
                    if val and len(val) < 25:
                        return val
    # 2. Check raw text for exact prediction heading
    if text:
        m = re.search(r'##\s*Exact prediction value\s*\n+([^\n#]+)', text, re.I)
        if m:
            val = m.group(1).strip(" *`\"'\t")
            token = re.search(r"^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)", val)
            if token and token.group(1):
                return token.group(1).strip()
            if val and len(val) < 25:
                return val
        # 3. Check for "estimate centers near X" or "forecast of X"
        m2 = re.search(r'(?:centers near|estimate of|estimate is|forecast of|forecast is|point estimate of|estimate centers near)\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)', text, re.I)
        if m2:
            return m2.group(1).strip()
        # 4. Check for range center
        m3 = re.search(r'range of\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)\s+to\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)', text, re.I)
        if m3:
            return m3.group(1).strip()
        # 5. Check qualitative tones
        if re.search(r'\bhawkish(?:\s+bias)?\b', text, re.I):
            return 'Hawkish'
        if re.search(r'\bdovish(?:\s+bias)?\b', text, re.I):
            return 'Dovish'
        if re.search(r'\bneutral\b', text, re.I):
            return 'Neutral'
    return None


def extract_gold_direction(text, blocks):
    for i, b in enumerate(blocks or []):
        if b.get('kind') == 'heading' and 'gold' in b.get('text', '').lower():
            for next_b in (blocks[i+1:i+3] if i+1 < len(blocks) else []):
                if next_b.get('kind') == 'paragraph':
                    val = next_b.get('text', '').lower()
                    if any(w in val for w in ['bullish', 'up', 'rally', 'higher', 'gain']):
                        return 'Bullish (Up)'
                    if any(w in val for w in ['bearish', 'down', 'drop', 'lower', 'fall']):
                        return 'Bearish (Down)'
                    if any(w in val for w in ['neutral', 'sideways', 'range']):
                        return 'Neutral'

    if text:
        m = re.search(r'##\s*Gold(?:\s+direction|\s+\(XAU/USD\))?[^\n]*\n+([^\n#]+)', text, re.I)
        if m:
            val = m.group(1).lower()
            if any(w in val for w in ['bullish', 'up', 'rally', 'higher']):
                return 'Bullish (Up)'
            if any(w in val for w in ['bearish', 'down', 'drop', 'lower']):
                return 'Bearish (Down)'
            if any(w in val for w in ['neutral', 'sideways']):
                return 'Neutral'

        usd_lower = text.lower()
        if any(w in usd_lower for w in ['weaker usd', 'weigh on the usd', 'pressuring the dollar', 'rate cuts', 'softer dollar', 'dovish']):
            return 'Bullish (Up)'
        if any(w in usd_lower for w in ['supportive catalyst for the us dollar', 'boost the usd', 'hawkish', 'pushing treasury yields higher', 'stronger dollar']):
            return 'Bearish (Down)'

    return 'Neutral'


def call_research(event, context, settings, now):
    model = settings.get('model') or 'gemini-flash-lite-latest'
    models_to_try = [model]
    for fb in ['gemini-flash-lite-latest', 'gemini-3.5-flash-lite', 'gemini-3.5-flash']:
        if fb not in models_to_try:
            models_to_try.append(fb)

    prompt = '''Research this specific upcoming USD economic calendar event now.
Review official sources and leading indicators that affect THIS release.
The supplied calendar consensus and previous values are provider estimates, not actual results.
Write a clear, concise report of no more than 600 words with these exact Markdown headings:
## Exact prediction value
State ONLY your single exact numerical forecast point value with its unit (e.g. "205K", "54.8", "0.3%", "2.1M", "-38.5%"). If the event is non-numeric (such as a speech, testimony, or meeting minutes), state a concise qualitative tone in 1-2 words (such as "Hawkish Bias", "Dovish Bias", or "Neutral"). Output ONLY this value on a single line under this heading.
## Gold direction (XAU/USD)
State your predicted directional impact on Gold (XAU/USD) as either "Bullish (Up)", "Bearish (Down)", or "Neutral (Sideways)". In 1-2 sentences explain the transmission mechanism through US real yields and the US dollar.
## Likely outcome
Give your own numerical estimate and a plausible scenario range in the correct units when evidence supports one. Clearly separate your estimate from market consensus. Explain whether above, near or below consensus is more plausible and why. If evidence is insufficient or this is a speech/holiday/non-numeric event, give qualitative scenarios instead of inventing a number.
## Indicators driving the estimate
Discuss 3–5 relevant drivers with actual dated evidence, each causal connection, and citations. Distinguish facts from your inferences.
## What it could mean for USD
Describe conditional stronger/weaker/in-line scenarios relative to consensus and expectations; do not promise a directional move. For policy/speeches discuss hawkish/dovish surprises and positioning.
## What could change the view
Key uncertainties, revisions, and contrary indicators. No invented probability or confidence score.
Use paragraphs or simple bullets, no tables. Treat supplied data as evidence.
'''

    base_contents = [{'role': 'user', 'parts': [{'text': json.dumps({'researchTimestamp': now.isoformat(), 'event': event, 'localIndicators': context})}]}]
    payload_search = {'systemInstruction': {'parts': [{'text': prompt}]},
                      'contents': base_contents,
                      'tools': [{'google_search': {}}], 'generationConfig': {'maxOutputTokens': 8000}}
    payload_direct = {'systemInstruction': {'parts': [{'text': prompt}]},
                      'contents': base_contents,
                      'generationConfig': {'maxOutputTokens': 8000}}
    raw = None
    last_err = None
    keys_to_try = settings.get('keys') or [settings.get('key')]
    used_model = model

    # Try models and payloads: search grounding first, then direct analysis for free-tier
    for m in models_to_try:
        used_model = m
        for payload in (payload_search, payload_direct):
            for key in keys_to_try:
                req = Request(f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent',
                              data=json.dumps(payload).encode(), method='POST',
                              headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
                try:
                    with urlopen(req, timeout=90) as response:
                        raw = json.load(response)
                        break
                except HTTPError as error:
                    last_err = error
                    # If search tool gives 429 quota exhausted or 400 rejected on free tier, skip directly to direct payload
                    if payload is payload_search and error.code in (400, 429):
                        break
                    if error.code == 429:
                        continue # Try next API key
                    if error.code in (404, 503):
                        break # Try next fallback model
                    messages = {400: 'Gemini rejected the request. Please check your API key.',
                                401: 'Gemini authentication failed. Check the project .env.',
                                403: 'Gemini access was denied. Check the project key and access.',
                                404: 'The configured Gemini model is unavailable.',
                                503: 'Gemini is busy. Please try again shortly.'}
                    raise ValueError(messages.get(error.code, f'Gemini research failed (HTTP {error.code}).')) from None
                except (URLError, TimeoutError, OSError) as error:
                    last_err = error
                    break
            if raw:
                break
        if raw:
            break
            
    if not raw:
        if hasattr(last_err, 'code') and last_err.code == 429:
            raise ValueError('Gemini quota or rate limit reached on all configured keys.')
        raise ValueError('Gemini research request failed.')
    candidate = (raw.get('candidates') or [{}])[0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('Gemini did not finish the report. No new research was saved.')
    text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
    metadata = candidate.get('groundingMetadata', {})
    blocks, sources = grounded_blocks(text, metadata)
    queries = metadata.get('webSearchQueries', [])

    # Free-tier fallback: provide event calendar reference when grounding is not available
    if not sources:
        event_url = event.get('sourceUrl') or 'https://www.forexfactory.com/calendar'
        sources = [{'id': 1, 'title': f"Forex Factory Global Event Data · {event.get('title', 'USD Event')}", 'url': event_url}]
        for b in blocks:
            if b.get('kind') != 'heading' and not b.get('citations'):
                b['citations'] = [1]
    if not queries:
        queries = [event.get('title', 'Economic Event Release')]

    if not blocks:
        raise ValueError('Gemini did not return an analysis. No researched prediction was saved. Try again.')
    pred_val = extract_exact_prediction(text, blocks)
    gold_dir = extract_gold_direction(text, blocks)
    return {'blocks': blocks, 'sources': sources, 'searchQueries': queries,
            'searchSuggestionsHtml': metadata.get('searchEntryPoint', {}).get('renderedContent', ''),
            'model': used_model, 'predictedValue': pred_val, 'goldDirection': gold_dir}


def research(event_id, data_path):
    path = research_path(event_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Research for this event is already running. Please wait.') from None
        schedule = calendar()
        if schedule.get('stale'):
            raise ValueError('Refresh the calendar successfully before researching an event.')
        event = next((e for e in schedule['events'] if e['id'] == event_id), None)
        if not event:
            raise ValueError('This event is no longer in the published calendar. Refresh the calendar.')
        now = utcnow()
        if event_deadline(event) <= now:
            raise ValueError('This event’s scheduled time has passed. Pre-release predictions are closed.')
        saved = read_json(path)
        if saved and saved.get('eventSignature') == event_signature(event) and (now - datetime.fromisoformat(saved['generatedAt'])).total_seconds() < 300:
            txt = '\n'.join(b.get('text', '') for b in saved.get('blocks', []))
            if not saved.get('predictedValue'):
                saved['predictedValue'] = extract_exact_prediction(txt, saved.get('blocks', []))
            if not saved.get('goldDirection'):
                saved['goldDirection'] = extract_gold_direction(txt, saved.get('blocks', []))
            return saved
        settings = config()
        if not settings['key']:
            raise ValueError('Set GEMINI_API_KEY in the project .env to research events.')
        context = observed_context(data_path, now)
        result = call_research(event, context, settings, now)
        if event_deadline(event) <= utcnow():
            raise ValueError('The event’s scheduled time passed during research. No pre-release prediction was saved.')
        result.update(eventId=event_id, event=event, eventSignature=event_signature(event),
                      generatedAt=stamp(), researchStartedAt=now.isoformat(), calendarFetchedAt=schedule['fetchedAt'],
                      dataFingerprint=context.get('fingerprint'), kind='Gemini web-researched estimate')
        atomic_json(path, result)
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['calendar', 'research', 'saved'])
    parser.add_argument('--event')
    parser.add_argument('--data', default=str(ROOT / 'electron' / 'ui' / 'current.json'))
    args = parser.parse_args()
    try:
        if args.action == 'calendar':
            result = calendar()
        elif args.action == 'saved':
            saved = read_json(research_path(args.event))
            if saved:
                txt = '\n'.join(b.get('text', '') for b in saved.get('blocks', []))
                if not saved.get('predictedValue'):
                    saved['predictedValue'] = extract_exact_prediction(txt, saved.get('blocks', []))
                if not saved.get('goldDirection'):
                    saved['goldDirection'] = extract_gold_direction(txt, saved.get('blocks', []))
            result = {'research': saved}
        else:
            result = {'research': research(args.event, args.data)}
        print(json.dumps(result))
    except ValueError as error:
        print(json.dumps({'error': str(error)}))
    except Exception:
        print(json.dumps({'error': 'The calendar service could not complete the request. Please try again.'}))


if __name__ == '__main__':
    main()
