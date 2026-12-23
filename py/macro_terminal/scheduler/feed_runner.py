"""Validate and run a whitelisted feed script (see feeds.json) as a subprocess with argv, never a shell."""
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'      # feeds.json and the whitelisted entry scripts
REGISTRY = json.loads((SCRIPTS / 'feeds.json').read_text())
_REFRESH_LOCKS: dict[str, threading.Lock] = {}


def argv_for(name, args):
    spec = REGISTRY.get(name)
    if not spec or name.startswith('_'):
        raise ValueError('Unknown feed.')
    args = [str(a) for a in (args or [])]
    allowed = []
    for a in args:
        if a in spec.get('flags', []) or a in spec.get('commands', []) or (spec.get('series') and re.fullmatch(r'[A-Z0-9]{2,20}', a)):
            allowed.append(a)
        else:
            raise ValueError('Argument not allowed for this feed.')
    return [sys.executable, str(SCRIPTS / spec['script']), *allowed], spec['timeoutMs'] / 1000


def kick_refresh(name):
    """Rebuild a feed off the request thread when the cache-first path returned needsRefresh/building."""
    spec = REGISTRY.get(name) or {}
    if '--refresh' not in spec.get('flags', []):
        return False
    lock = _REFRESH_LOCKS.setdefault(name, threading.Lock())
    if not lock.acquire(blocking=False):
        return False

    def runner():
        try:
            cmd, timeout = argv_for(name, ['--refresh'])
            # Background rebuild must block-fetch nested caches (e.g. gold-daily-gcf).
            # Keeping MACRO_WEB_MODE=1 here left cold caches stuck on "building" forever.
            env = {**os.environ, 'MACRO_WEB_MODE': '0'}
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
            if result.returncode != 0:
                err = (result.stderr or result.stdout or '').strip()[:500]
                print(f'feed-refresh {name} failed rc={result.returncode}: {err}', file=sys.stderr, flush=True)
        except Exception as error:
            print(f'feed-refresh {name} error: {error}', file=sys.stderr, flush=True)
        finally:
            lock.release()

    threading.Thread(target=runner, name=f'feed-refresh-{name}', daemon=True).start()
    return True


def run(name, args=None, stdin=None):
    cmd, timeout = argv_for(name, args)
    env = {**os.environ}
    # Explicit --refresh must block-fetch nested caches even on Cloud Run.
    if args and '--refresh' in [str(a) for a in args]:
        env['MACRO_WEB_MODE'] = '0'
    out = subprocess.run(
        cmd,
        input=json.dumps(stdin) if stdin is not None else '',
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    ).stdout
    payload = json.loads(out)
    web = os.environ.get('MACRO_WEB_MODE', '').strip().lower() in ('1', 'true', 'yes')
    if web and isinstance(payload, dict) and (payload.get('needsRefresh') or payload.get('building')):
        kick_refresh(name)
    return payload
