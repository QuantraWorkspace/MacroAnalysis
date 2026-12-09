"""Optional LLM text generation with automatic multi-key and multi-provider failover.
Returns None when no key is configured (callers fall back to rules)."""
from http_util import open_url

from config import TIMEOUT_GEMINI
from llm_client import generate_content, has_any_key


def has_key():
    from forecast import config
    try:
        return has_any_key(config())
    except ValueError:
        return False


def generate_text(prompt, max_tokens=700, opener=None):
    opener = opener or open_url        # resolved per call, so patching gemini.open_url applies
    from forecast import config
    settings = config()
    if not has_any_key(settings):
        return None
    raw, _, _, _ = generate_content(
        contents=[dict(parts=[dict(text=prompt)])],
        settings=settings,
        timeout=TIMEOUT_GEMINI,
        generation_config=dict(temperature=0.3, maxOutputTokens=max_tokens),
        search=False,
        opener=opener,
    )
    parts = (raw.get('candidates') or [{}])[0].get('content', {}).get('parts', [])
    text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
    if text:
        return text
    raise ValueError('Intelligent Engine quota reached on all keys or empty reply.')
