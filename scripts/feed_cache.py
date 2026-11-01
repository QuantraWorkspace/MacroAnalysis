"""Last-good response cache for live feeds, so failures show cached data instead of nothing."""
from datetime import datetime, timezone
import json
from pathlib import Path

from live_data import atomic_json

from config import CACHE_DIR


def _path(key, cache_dir=None):
    safe = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in key)
    return Path(cache_dir or CACHE_DIR) / f'{safe}.json'


def save(key, payload, cache_dir=None, now=None):
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec='seconds')
    atomic_json(_path(key, cache_dir), dict(savedAt=stamp, payload=payload))
    return stamp


def load(key, cache_dir=None):
    path = _path(key, cache_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) and 'payload' in data else None
    except (OSError, ValueError):
        return None


def with_cache(key, fetch, cache_dir=None, now=None):
    """Run fetch(); on success cache it. On failure return the cached payload marked offline.

    Returns (payload, offline_info). offline_info is None for a live result, otherwise
    dict(offline=True, cachedAt=..., offlineReason=...). Raises if nothing is cached.
    """
    try:
        payload = fetch()
    except Exception as error:
        cached = load(key, cache_dir)
        reason = str(error) if isinstance(error, ValueError) else 'Source unavailable.'
        if not cached:
            raise ValueError(f'{reason} No cached data available yet.') from None
        return cached['payload'], dict(offline=True, cachedAt=cached['savedAt'], offlineReason=reason)
    save(key, payload, cache_dir, now)
    return payload, None


def cached_or_fetch(key, fetch, ttl_hours, force=False, cache_dir=None):
    """Return a fresh-enough cached payload, else fetch and cache. Errors come back as {'error': ...}."""
    try:
        cached = load(key, cache_dir)
        if cached and not force:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(cached['savedAt'])).total_seconds()
            if age < ttl_hours * 3600:
                return cached['payload']
        payload = fetch()
        save(key, payload, cache_dir)
        return payload
    except Exception as error:
        cached = load(key, cache_dir)
        if cached:
            return {**cached['payload'], 'offline': True, 'cachedAt': cached['savedAt'], 'offlineReason': str(error) if isinstance(error, ValueError) else 'Source unavailable.'}
        return {'error': str(error) if isinstance(error, ValueError) else 'Data unavailable.'}
