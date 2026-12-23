"""Last-good response cache for live feeds, so failures show cached data instead of nothing."""
from datetime import datetime, timezone
import json
from pathlib import Path

from live_data import atomic_json

from config import CACHE_DIR, SERIES_ARCHIVE_DIR


def _path(key, cache_dir=None):
    safe = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in key)
    return Path(cache_dir or CACHE_DIR) / f'{safe}.json'


def snapshot(key, payload, when, archive_dir=None):
    """Timestamped copy of a fetched payload under SERIES_ARCHIVE_DIR/<key>/, written only when it changed."""
    from hashlib import sha256
    d = Path(archive_dir or SERIES_ARCHIVE_DIR) / _path(key).stem
    digest = sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    marker = d / 'latest.sha256'
    try:
        if marker.read_text() == digest:
            return None
    except OSError:
        pass
    path = d / f'{when.strftime("%Y%m%dT%H%M%SZ")}.json'
    atomic_json(path, dict(savedAt=when.isoformat(timespec='seconds'), payload=payload))
    marker.write_text(digest)
    return path


def save(key, payload, cache_dir=None, now=None, archive=True):
    when = now or datetime.now(timezone.utc)
    stamp = when.isoformat(timespec='seconds')
    atomic_json(_path(key, cache_dir), dict(savedAt=stamp, payload=payload))
    if archive and cache_dir is None:   # tests pass a temp cache_dir; only real fetches are archived
        try:
            snapshot(key, payload, when)
        except (OSError, TypeError, ValueError):
            pass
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


FAILED_RETRY_S = 3600     # after a failed refresh with a cached copy, serve that copy this long before fetching again


def _failure_path(key, cache_dir=None):
    return _path(key, cache_dir).with_suffix('.failed')


def _last_good(cached, reason):
    if not isinstance(cached['payload'], dict):
        return cached['payload']                                           # list payloads: last good copy as-is
    return {**cached['payload'], 'offline': True, 'cachedAt': cached['savedAt'], 'offlineReason': reason}


def _recent_failure(key, cache_dir, window_s):
    """The reason of a failed refresh newer than window_s seconds, else None."""
    try:
        failed = json.loads(_failure_path(key, cache_dir).read_text())
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(failed['failedAt'])).total_seconds()
        return failed['reason'] if 0 <= age < window_s else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def cached_or_fetch(key, fetch, ttl_hours, force=False, cache_dir=None, allow_blocking_fetch=None):
    """Return a fresh-enough cached payload, else fetch and cache. Errors come back as {'error': ...}.
    A failed refresh with a cached copy serves that copy, and keeps serving it without fetching for up to an hour,
    so a source that keeps failing does not cost a slow request on every call.

    When allow_blocking_fetch is False (Cloud Run / Cloudflare), a stale or missing cache never triggers a
    multi-minute upstream fetch on the request thread — stale last-good is returned, or {'error', 'building'}.
    In MACRO_WEB_MODE, blocking fetches default off unless force=True (background --refresh).
    """
    if allow_blocking_fetch is None:
        import os
        web = os.environ.get('MACRO_WEB_MODE', '').strip().lower() in ('1', 'true', 'yes')
        allow_blocking_fetch = force or not web
    try:
        cached = load(key, cache_dir)
        if cached and not force:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(cached['savedAt'])).total_seconds()
            if age < ttl_hours * 3600:
                return cached['payload']
            reason = _recent_failure(key, cache_dir, min(FAILED_RETRY_S, ttl_hours * 3600))
            if reason is not None:
                return _last_good(cached, reason)
            if not allow_blocking_fetch:
                return {**_last_good(cached, 'Refreshing…'), 'stale': True, 'needsRefresh': True}
        if not allow_blocking_fetch and not force:
            if cached:
                return {**_last_good(cached, 'Refreshing…'), 'stale': True, 'needsRefresh': True}
            return {'error': f'{key} data is building. Retry in about a minute.', 'building': True}
        payload = fetch()
        if not (isinstance(payload, dict) and payload.get('error')):      # never cache an error payload
            save(key, payload, cache_dir)
            _failure_path(key, cache_dir).unlink(missing_ok=True)
        return payload
    except Exception as error:
        reason = str(error) if isinstance(error, ValueError) else 'Source unavailable.'
        cached = load(key, cache_dir)
        if cached:
            try:
                atomic_json(_failure_path(key, cache_dir), dict(failedAt=datetime.now(timezone.utc).isoformat(timespec='seconds'), reason=reason))
            except (OSError, TypeError, ValueError):
                pass
            return _last_good(cached, reason)
        return {'error': str(error) if isinstance(error, ValueError) else 'Data unavailable.'}
