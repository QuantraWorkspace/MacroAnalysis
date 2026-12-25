"""FRED/ALFRED API keys: collect FRED_API_KEY plus numbered extras, round-robin, retry on throttle or a rejected key.

Never logs key values. FRED_API_KEY2 and FRED_API_KEY_2 are both accepted.
"""
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
import os
import re
import threading

from . import config as _cfg
from .env_file import env_file_value
from .env_util import env_value

_KEY_RE = re.compile(r'^FRED_API_KEY(?:_?([1-9]\d*))?$')
_lock = threading.Lock()
_cursor = 0


def _default_env_file():
    return _cfg.ENV_FILE if _cfg.ENV_FILE.exists() or not _cfg.SEED_ENV_FILE.exists() else _cfg.SEED_ENV_FILE


def _names_in_file(path):
    names = set()
    if not path or not Path(path).exists():
        return names
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        key, sep, _value = line.strip().removeprefix('export ').partition('=')
        name = key.strip()
        if sep and _KEY_RE.match(name):
            names.add(name)
    return names


def _sort_name(name):
    matched = _KEY_RE.match(name)
    if name == 'FRED_API_KEY':
        return (0, 0, name)
    return (1, int(matched.group(1)), name)


def fred_key_names(env_file=None):
    path = Path(env_file) if env_file is not None else _default_env_file()
    names = {'FRED_API_KEY'}
    names.update(name for name in os.environ if _KEY_RE.match(name))
    names.update(_names_in_file(path))
    if env_file is None:
        names.update(name for name in _cfg.MANAGED_KEYS if _KEY_RE.match(name))
    return sorted(names, key=_sort_name)


def fred_keys(env_file=None):
    """Return unique FRED API keys in primary-then-numbered order."""
    found = []
    seen = set()
    for name in fred_key_names(env_file):
        value = (env_value(name, env_file) or '').strip()
        if not value and env_file is not None:
            value = (env_file_value(name, env_file) or '').strip()
        if value and value not in seen:
            seen.add(value)
            found.append(value)
    return found


def has_fred_key(env_file=None):
    return bool(fred_keys(env_file))


def reset_fred_key_cursor():
    global _cursor
    with _lock:
        _cursor = 0


def _rotated(keys):
    global _cursor
    with _lock:
        start = _cursor % len(keys)
        _cursor += 1
    return keys[start:] + keys[:start]


def next_fred_key(env_file=None):
    keys = fred_keys(env_file)
    if not keys:
        return ''
    return _rotated(keys)[0]


def _read_http_error(error):
    body = ''
    try:
        body = error.read(2000).decode('utf-8', 'ignore')
    except Exception:  # noqa: BLE001
        body = ''
    replay = HTTPError('https://api.stlouisfed.org/', error.code, error.msg, error.hdrs, BytesIO(body.encode('utf-8', 'ignore')))
    return replay, body


def _retryable(error, body):
    if error.code in (401, 403, 429):
        return True
    text = (body or '').lower()
    return error.code == 400 and ('api_key' in text or 'not registered' in text)


def _default_get(url, timeout=None):
    from .config import TIMEOUT_FRED, UA_FRED_CSV
    from .http_util import http_get
    return http_get(url, timeout=timeout or TIMEOUT_FRED, headers={'User-Agent': UA_FRED_CSV, 'Accept': 'application/json'})


def fred_get(base_url, params, get=None, env_file=None, timeout=None):
    """GET a FRED/ALFRED URL, rotating keys and retrying the next key on 429 or a rejected key."""
    available = fred_keys(env_file)
    if not available:
        raise ValueError('FRED_API_KEY not set')
    keys = _rotated(available)
    last = None
    for index, key in enumerate(keys):
        query = dict(params)
        query['api_key'] = key
        url = f'{base_url}?{urlencode(query)}'
        try:
            if get is None:
                return _default_get(url, timeout=timeout)
            return get(url)
        except HTTPError as error:
            replay, body = _read_http_error(error)
            last = replay
            if index < len(keys) - 1 and _retryable(replay, body):
                continue
            raise replay from None
    raise last
