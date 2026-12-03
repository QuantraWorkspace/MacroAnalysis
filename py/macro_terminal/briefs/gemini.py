"""Optional Gemini text generation. Returns None when no key is configured (callers fall back to rules)."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request
from http_util import open_url

from config import GEMINI_GENERATE_URL, TIMEOUT_GEMINI


def has_key():
    from forecast import config
    try:
        return bool(config().get('key'))
    except ValueError:
        return False


def generate_text(prompt, max_tokens=700, opener=None):
    opener = opener or open_url        # resolved per call, so patching gemini.open_url applies
    from forecast import config
    settings = config()
    if not settings.get('key'):
        return None
    body = dict(contents=[dict(parts=[dict(text=prompt)])],
                generationConfig=dict(temperature=0.3, maxOutputTokens=max_tokens))
    for key in settings.get('keys') or [settings['key']]:
        req = Request(GEMINI_GENERATE_URL.format(model=settings['model']), data=json.dumps(body).encode(), method='POST',
                      headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
        try:
            with opener(req, timeout=TIMEOUT_GEMINI) as r:
                raw = json.load(r)
        except HTTPError as e:
            if e.code == 429:
                continue
            raise ValueError(f'Intelligent Engine request failed (HTTP {e.code}).') from None
        except (URLError, TimeoutError):
            raise ValueError('Intelligent Engine unreachable.') from None
        parts = (raw.get('candidates') or [{}])[0].get('content', {}).get('parts', [])
        text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
        if text:
            return text
    raise ValueError('Intelligent Engine quota reached on all keys or empty reply.')
