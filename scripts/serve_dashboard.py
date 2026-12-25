"""Dashboard server. Local loopback by default; Cloud Run web mode via MACRO_WEB_MODE=1."""
from config import LOOPBACK_NAMES, SERVER_HOST, SERVER_PORT
from log_util import warn
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, unquote
from pathlib import Path
import argparse
import hashlib
import hmac
import json
from config import FEED_MAX_INPUT_BYTES
import os
import re
import secrets
import threading
import time
from live_data import OUT, refresh
from forecast import config, generate, context

WEB_MODE = os.environ.get('MACRO_WEB_MODE', '').strip().lower() in ('1', 'true', 'yes')
SITE_PASSWORD = (os.environ.get('MACRO_SITE_PASSWORD') or '').strip()
SESSION_SECRET = (os.environ.get('MACRO_SESSION_SECRET') or '').strip() or secrets.token_urlsafe(32)
TOKEN = (os.environ.get('MACRO_CSRF_SECRET') or '').strip() or secrets.token_urlsafe(32)
AUTH_COOKIE = 'macro_auth'
LOCK = threading.Lock()
# Background job state for Cloud Run / Cloudflare (long FRED refresh must not block HTTP).
JOB_GUARD = threading.Lock()
JOB = {'name': None, 'error': None, 'startedAt': None, 'progress': None}
JOB_STALE_SECONDS = 420
# FX rebuild can take 1–3 minutes; never hold the HTTP request open (Cloudflare ~100s 524).
FX_REFRESH_LOCK = threading.Lock()
EVENT_REACTIONS_LOCK = threading.Lock()


def kick_event_reactions_refresh():
    """Rebuild event-reaction history off the request thread."""
    if not EVENT_REACTIONS_LOCK.acquire(blocking=False):
        return False

    def runner():
        try:
            import subprocess
            import sys as _sys
            env = {**os.environ, 'MACRO_WEB_MODE': '0'}
            subprocess.run(
                [_sys.executable, str(Path(__file__).with_name('event_reaction.py'))],
                capture_output=True, timeout=120, text=True, env=env,
            )
        except Exception as error:
            warn('event-reactions refresh', error)
        finally:
            EVENT_REACTIONS_LOCK.release()

    threading.Thread(target=runner, name='macro-event-reactions', daemon=True).start()
    return True


def kick_fx_scorecards_refresh():
    """Rebuild FX scorecards off the request thread. Returns False if a rebuild is already running."""
    if not FX_REFRESH_LOCK.acquire(blocking=False):
        return False

    def runner():
        try:
            import fx_scorecards as fx
            fx.refresh_scorecards()
        except Exception as error:
            warn('fx-scorecards refresh', error)
        finally:
            FX_REFRESH_LOCK.release()

    threading.Thread(target=runner, name='macro-fx-scorecards', daemon=True).start()
    return True


MACRO_SNAPSHOT_TTL_H = 6


def _macro_snapshot_stale(max_age_h=MACRO_SNAPSHOT_TTL_H):
    try:
        data = current()
        stamp = data.get('refreshedAt')
        if not stamp:
            return True
        from datetime import datetime, timezone
        age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(stamp)).total_seconds() / 3600
        if age_h >= max_age_h:
            return True
        for series in data.get('series') or []:
            if series.get('id') in ('ism', 'services') and (series.get('release') or {}).get('state') == 'overdue':
                return True
        return False
    except Exception:
        return True


def kick_macro_refresh():
    """Refresh the macro snapshot off the request thread."""
    def refresh_job():
        data = refresh(progress=set_job_progress)
        _with_vintages(data, fetch=True)
        try:
            from build_dashboard import render
            render(data)
        except Exception as error:
            warn('vintages render', error)

    if WEB_MODE:
        return begin_background_job('refresh', refresh_job)
    if not LOCK.acquire(blocking=False):
        return False

    def runner():
        try:
            refresh_job()
        except Exception as error:
            warn('macro refresh', error)
        finally:
            LOCK.release()

    threading.Thread(target=runner, name='macro-snapshot-refresh', daemon=True).start()
    return True


LIVE_FEEDS = (
    ('fed', 'FED_TTL_H'),
    ('fed-brief', 'FED_TTL_H'),
    ('liquidity', 'LIQUIDITY_TTL_H'),
    ('gold-drivers', 'GOLD_DRIVERS_TTL_H'),
    ('cme-gold', 'CME_GOLD_TTL_H'),
    ('cross-asset', 'CROSS_ASSET_TTL_H'),
    ('cot', 'COT_TTL_H'),
    ('gold-bias-v2', 'GOLD_V2_TTL_H'),
    ('news', None),
)
LIVE_REFRESH_EVERY_S = 15 * 60


def kick_feed_refresh(name):
    from feed_runner import kick_refresh
    return kick_refresh(name)


def _feed_cache_stale(key, ttl_hours):
    from datetime import datetime, timezone
    from feed_cache import load
    cached = load(key)
    if not cached:
        return True
    try:
        age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(cached['savedAt'])).total_seconds() / 3600
    except (TypeError, ValueError, KeyError):
        return True
    return age_h >= float(ttl_hours)


def refresh_live_feeds():
    """Rebuild stale live feeds off the request thread."""
    import config
    if _feed_cache_stale('fx-scorecards', config.FX_SCORECARDS_TTL_H):
        kick_fx_scorecards_refresh()
    if _macro_snapshot_stale():
        kick_macro_refresh()
    news_ttl_h = getattr(config, 'NEWS_TTL_MIN', 20) / 60
    for name, ttl_attr in LIVE_FEEDS:
        ttl_h = news_ttl_h if ttl_attr is None else getattr(config, ttl_attr)
        if _feed_cache_stale(name, ttl_h):
            kick_feed_refresh(name)


def start_live_refresh_loop():
    """Keep FX, the macro snapshot and the other live feeds current without waiting for a click."""

    def loop():
        while True:
            try:
                refresh_live_feeds()
            except Exception as error:
                warn('live refresh loop', error)
            time.sleep(LIVE_REFRESH_EVERY_S)

    threading.Thread(target=loop, name='macro-live-refresh', daemon=True).start()


def set_job_progress(done, total, detail=''):
    total = max(int(total or 0), 0)
    done = max(0, min(int(done or 0), total if total else int(done or 0)))
    JOB['progress'] = {
        'done': done,
        'total': total,
        'detail': str(detail or '')[:80],
        'pct': int(round(100.0 * done / total)) if total else 0,
    }

LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Macro Terminal · Sign in</title>
<link rel="icon" href="/image/logo.png" type="image/png">
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;font-family:Urbanist,ui-sans-serif,system-ui,sans-serif;
background:#0d0e13;color:#f2f3f7}
form{width:min(360px,92vw);padding:28px;border:1px solid rgba(255,255,255,.10);border-radius:22px;background:rgba(22,22,30,.56);backdrop-filter:blur(26px)}
.brand{display:flex;align-items:center;gap:12px;margin-bottom:18px}
.brand img{width:40px;height:40px;border-radius:12px;object-fit:cover;box-shadow:0 0 0 1px rgba(255,255,255,.10)}
.brand-text{display:flex;flex-direction:column;line-height:1.15}
.brand-text strong{font-size:1rem;letter-spacing:-.02em}
.brand-text span{margin-top:3px;font-size:.68rem;font-weight:600;letter-spacing:.14em;text-transform:uppercase;color:#9aa0b0}
h1{margin:0 0 6px;font-size:1.25rem}p{margin:0 0 18px;color:#c3c6d1;font-size:.92rem}
input,button{width:100%;box-sizing:border-box;font:inherit;padding:12px 14px;border-radius:12px;border:1px solid rgba(255,255,255,.18)}
input{background:rgba(255,255,255,.06);color:#f2f3f7;margin-bottom:12px}button{background:#34d399;color:#06281a;border:0;cursor:pointer;font-weight:600}
.error{color:#ff8a7a;min-height:1.2em;margin:0 0 10px;font-size:.9rem}
</style></head><body>
<form method="post" action="/api/login" id="login">
<div class="brand"><img src="/image/logo.png" width="40" height="40" alt="FinhubKH"><div class="brand-text"><strong>Macro Terminal</strong><span>FinhubKH</span></div></div>
<h1>Sign in</h1>
<p>Shared access for finhubkh · macro.finhubkh.com</p>
<p class="error" id="err"></p>
<input type="password" name="password" id="password" placeholder="Site password" autocomplete="current-password" required>
<button type="submit">Sign in</button>
</form>
<script>
const err=document.getElementById('err');
document.getElementById('login').addEventListener('submit',async(e)=>{
  e.preventDefault(); err.textContent='';
  try{
    const password=document.getElementById('password').value;
    const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({password}),credentials:'same-origin'});
    const j=await r.json().catch(()=>({}));
    if(!r.ok){err.textContent=j.error||'Sign-in failed';return;}
    location.href='/';
  }catch(ex){err.textContent='Network error';}
});
</script></body></html>
"""


def public_hosts():
    raw = os.environ.get('MACRO_PUBLIC_HOSTS') or 'macro.finhubkh.com'
    hosts = {h.strip().lower() for h in raw.split(',') if h.strip()}
    hosts.update(LOOPBACK_NAMES)
    return hosts


def loopback_hosts(port):
    return tuple(f'{name}:{port}' for name in LOOPBACK_NAMES)


def allowed_origins(port):
    origins = [f'http://{host}' for host in loopback_hosts(port)]
    if WEB_MODE:
        for host in public_hosts():
            if host in LOOPBACK_NAMES:
                continue
            origins.append(f'https://{host}')
            origins.append(f'http://{host}')
    return tuple(origins)


def auth_cookie_value():
    if not SITE_PASSWORD:
        return ''
    return hmac.new(SESSION_SECRET.encode(), SITE_PASSWORD.encode(), hashlib.sha256).hexdigest()


def parse_cookies(header):
    cookies = {}
    if not header:
        return cookies
    for part in header.split(';'):
        if '=' not in part:
            continue
        key, value = part.split('=', 1)
        cookies[key.strip()] = unquote(value.strip())
    return cookies


def _vintage_rows(series_id):
    from alfred import fetch_first_release, status
    from feed_cache import cached_or_fetch
    if not status()['available']:
        return None
    # Refresh runs off the request thread in web mode, so ALFRED may block.
    rows = cached_or_fetch(
        f'alfred-first-v3-{series_id}',
        lambda: fetch_first_release(series_id),
        24,
        force=WEB_MODE,
        allow_blocking_fetch=True,
    )
    return rows if isinstance(rows, list) and rows else None


def _with_vintages(data, fetch=False):
    try:
        from vintages import attach
        attach(data, fetch=fetch, loader=_vintage_rows if fetch else None)
    except Exception as error:
        warn('vintages', error)
    if fetch:
        try:
            from database import save_macro_snapshot, checkpoint_db
            save_macro_snapshot('current', data)
            checkpoint_db()
        except Exception as error:
            warn('vintages persist', error)
    return data


def current():
    try:
        from database import get_macro_snapshot
        data = get_macro_snapshot('current')
        if data:
            return _with_vintages(data)
    except Exception as error:
        warn('serve_dashboard', error)
    for name in ('current.json', 'data.json'):
        path = OUT / name
        if path.exists():
            return _with_vintages(json.loads(path.read_text()))
    raise FileNotFoundError(f'No macro snapshot found under {OUT}')


def job_busy():
    if WEB_MODE:
        return JOB['name'] is not None
    return LOCK.locked()


def begin_background_job(name, work):
    """Start refresh/forecast off the request thread. Returns False if another job is active."""
    with JOB_GUARD:
        if JOB['name'] is not None:
            if JOB['startedAt'] and (time.time() - JOB['startedAt']) > JOB_STALE_SECONDS:
                JOB.update(name=None, error='Previous job timed out. Retry.', startedAt=None)
            else:
                return False
        JOB.update(name=name, error=None, startedAt=time.time(), progress=None)

    def runner():
        try:
            work()
        except ValueError as error:
            JOB['error'] = str(error)
        except Exception as error:
            warn('serve_dashboard', error)
            JOB['error'] = 'The operation failed. Previous data was preserved. Retry or check the server.'
        finally:
            with JOB_GUARD:
                JOB['name'] = None
                JOB['startedAt'] = None
                JOB['progress'] = None

    threading.Thread(target=runner, name=f'macro-{name}', daemon=True).start()
    return True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log key-bearing requests or provider response bodies.

    def host_allowed(self):
        host = (self.headers.get('Host') or '').split(':')[0].strip().lower()
        if not host:
            return False
        if WEB_MODE:
            if host in public_hosts():
                return True
            # Cloud Run default URL / health probes.
            if host.endswith('.run.app'):
                return True
            return False
        return (self.headers.get('Host') or '') in loopback_hosts(self.server.server_port)

    def allowed(self):
        return self.host_allowed()

    def is_authenticated(self):
        if not WEB_MODE:
            return True
        if not SITE_PASSWORD:
            return False
        cookies = parse_cookies(self.headers.get('Cookie'))
        provided = cookies.get(AUTH_COOKIE, '')
        expected = auth_cookie_value()
        return bool(provided) and hmac.compare_digest(provided, expected)

    def set_auth_cookie(self, headers):
        secure = '; Secure' if WEB_MODE else ''
        headers.append(
            f'Set-Cookie: {AUTH_COOKIE}={auth_cookie_value()}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000{secure}'
        )

    def clear_auth_cookie(self, headers):
        secure = '; Secure' if WEB_MODE else ''
        headers.append(f'Set-Cookie: {AUTH_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{secure}')

    def reply(self, payload, status=200, mime='application/json', filename=None, extra_headers=None):
        body = json.dumps(payload, allow_nan=False).encode() if mime == 'application/json' else payload
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        if filename is not None:
            safe_name = re.sub(r'[^a-zA-Z0-9._-]', '_', Path(filename).name)
            self.send_header('Content-Disposition', f'attachment; filename="{safe_name}"')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header(
            'Content-Security-Policy',
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        for header in extra_headers or []:
            name, value = header.split(':', 1)
            self.send_header(name.strip(), value.strip())
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    def _serve_ui_asset(self, path):
        base = OUT.resolve()
        # /favicon.ico shares the Journal mark.
        rel = 'image/logo.png' if path == '/favicon.ico' else path.lstrip('/')
        target = (OUT / rel).resolve()
        if not (target.is_file() and (base == target or base in target.parents)):
            return self.reply({'error': 'Not found'}, 404)
        mime = {
            '.css': 'text/css',
            '.js': 'text/javascript',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.webp': 'image/webp',
            '.svg': 'image/svg+xml',
            '.ico': 'image/x-icon',
            '.woff': 'font/woff',
            '.woff2': 'font/woff2',
            '.ttf': 'font/ttf',
            '.map': 'application/json',
        }.get(target.suffix.lower(), 'application/octet-stream')
        return self.reply(target.read_bytes(), mime=mime)

    def do_GET(self):
        if not self.allowed():
            return self.reply({'error': 'Invalid host'}, 403)
        path = urlsplit(self.path).path
        if path == '/api/health':
            return self.reply({'ok': True, 'service': 'macro-terminal'})
        if WEB_MODE and not self.is_authenticated():
            if path in ('/', '/index.html', '/login'):
                return self.reply(LOGIN_PAGE, mime='text/html; charset=utf-8')
            # Public brand assets for the login screen (same FinhubKH mark as Journal).
            if path in ('/image/logo.png', '/favicon.ico'):
                return self._serve_ui_asset(path)
            return self.reply({'error': 'Authentication required'}, 401)
        if path in ('/', '/index.html'):
            return self.reply((OUT / 'index.html').read_bytes(), mime='text/html; charset=utf-8')
        if path.startswith('/vendor/') or path.startswith('/dist/') or path.startswith('/image/'):
            return self._serve_ui_asset(path)
        if path == '/api/heartbeat':
            from heartbeat import report
            return self.reply(report())
        if path == '/api/workspace':
            from workspace import read
            try:
                return self.reply(read())
            except (ValueError, OSError):
                return self.reply({'error': 'Workspace could not be read.'}, 503)
        if path == '/api/calendar':
            from economic_calendar import calendar
            try:
                return self.reply(calendar())
            except ValueError as error:
                return self.reply({'error': str(error)}, 503)
        if path == '/api/release-tape':
            from release_tape import tape
            try:
                return self.reply(tape())
            except Exception as error:
                warn('release tape', error)
                return self.reply({'error': 'Release reaction tape is unavailable.', 'events': {}}, 503)
        if path == '/api/event-reactions':
            import subprocess, sys as _sys
            from datetime import datetime, timezone
            from feed_cache import load
            from config import EVENT_REACTIONS_TTL_H
            if WEB_MODE:
                cached = load('event-reactions')
                if cached:
                    payload = dict(cached['payload']) if isinstance(cached.get('payload'), dict) else cached.get('payload')
                    try:
                        age = (datetime.now(timezone.utc) - datetime.fromisoformat(cached['savedAt'])).total_seconds()
                    except (TypeError, ValueError, KeyError):
                        age = EVENT_REACTIONS_TTL_H * 3600
                    if age >= EVENT_REACTIONS_TTL_H * 3600:
                        kick_event_reactions_refresh()
                        if isinstance(payload, dict):
                            payload = {**payload, 'stale': True, 'cachedAt': cached.get('savedAt')}
                    return self.reply(payload)
                kick_event_reactions_refresh()
                return self.reply({'error': 'Event reaction data is building. Retry in about a minute.', 'building': True})
            try:
                out = subprocess.run(
                    [_sys.executable, str(Path(__file__).with_name('event_reaction.py'))],
                    capture_output=True, timeout=60, text=True,
                ).stdout
                return self.reply(json.loads(out))
            except (subprocess.TimeoutExpired, ValueError, OSError):
                return self.reply({'error': 'Event reaction data is unavailable or timed out.'}, 503)
        if path == '/api/fx-scorecards':
            import fx_scorecards as fx
            want_refresh = bool(parse_qs(urlsplit(self.path).query).get('refresh'))
            try:
                # Never sync-rebuild in web mode — Cloudflare 524s ~100s while FRED/CB fetches run.
                payload, needs_refresh = fx.scorecards(
                    refresh=want_refresh,
                    allow_sync_build=not WEB_MODE,
                )
                if needs_refresh or want_refresh:
                    kick_fx_scorecards_refresh()
                return self.reply(payload)
            except ValueError:
                kick_fx_scorecards_refresh()
                return self.reply({
                    'error': 'FX scorecard data is building. Retry in about a minute.',
                    'building': True,
                }, 503)
            except Exception as error:
                warn('fx-scorecards', error)
                kick_fx_scorecards_refresh()
                return self.reply({'error': 'FX scorecard data is unavailable.'}, 503)
        if path == '/api/event-research':
            from economic_calendar import saved_report
            event_id = parse_qs(urlsplit(self.path).query).get('eventId', [''])[0]
            try:
                return self.reply({'research': saved_report(event_id)})
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            except OSError:
                return self.reply({'error': 'Saved analysis could not be read.'}, 503)
        if path == '/api/analytics':
            from app_accuracy import report
            try:
                return self.reply(report(current()))
            except (ValueError, OSError):
                return self.reply({'error': 'Accuracy dashboard could not read saved outcomes.'}, 503)
        if path == '/api/accuracy':
            from accuracy import report
            return self.reply(report())
        if path == '/api/status':
            try:
                c = config()
            except ValueError as e:
                return self.reply({'error': str(e)}, 400)
            data = current()
            return self.reply({
                'csrf': TOKEN, 'keyConfigured': bool(c['key']), 'model': c['model'],
                'refreshedAt': data.get('refreshedAt'), 'mode': data.get('mode'),
                'busy': job_busy(), 'job': JOB['name'], 'jobError': JOB['error'],
                'jobProgress': JOB.get('progress'),
                'webMode': WEB_MODE,
            })
        if path == '/api/data':
            return self.reply(current())
        if path == '/api/forecast':
            result = None
            try:
                from database import get_latest_forecast_run
                result = get_latest_forecast_run()
            except Exception as error:
                warn('serve_dashboard', error)
            if not result:
                f = OUT / 'forecast.json'
                result = json.loads(f.read_text()) if f.exists() else None
            if result:
                result.pop('input', None)
            return self.reply({'forecast': result})
        if path == '/api/forecast-context':
            try:
                ctx = context(current())
                return self.reply({'targets': len(ctx['targets']), 'excluded': ctx['excluded']})
            except ValueError as e:
                return self.reply({'error': str(e)}, 400)
        if path == '/archive.html':
            f = OUT / 'archive.html'
            if f.exists():
                return self.reply(f.read_bytes(), mime='text/html; charset=utf-8')
        return self.reply({'error': 'Not found'}, 404)

    def do_POST(self):
        if not self.allowed():
            return self.reply({'error': 'Invalid host'}, 403)
        path = urlsplit(self.path).path
        origin = self.headers.get('Origin')
        allowed = allowed_origins(self.server.server_port)

        if path == '/api/login':
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 4096:
                    return self.reply({'error': 'Request too large'}, 413)
                body = json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(body, dict):
                    raise ValueError('Invalid request')
            except (ValueError, TypeError):
                return self.reply({'error': 'Invalid JSON request'}, 400)
            if origin is not None and origin not in allowed:
                return self.reply({'error': 'Request origin or session token rejected'}, 403)
            password = body.get('password')
            if not isinstance(password, str) or not SITE_PASSWORD or not hmac.compare_digest(password, SITE_PASSWORD):
                return self.reply({'error': 'Invalid password'}, 401)
            headers = []
            self.set_auth_cookie(headers)
            return self.reply({'success': True}, extra_headers=headers)

        if path == '/api/logout':
            headers = []
            self.clear_auth_cookie(headers)
            return self.reply({'success': True}, extra_headers=headers)

        if WEB_MODE and not self.is_authenticated():
            return self.reply({'error': 'Authentication required'}, 401)

        # Fixed allow-list built from our own port/public hosts, never echoed from Host.
        if origin is not None and origin not in allowed or self.headers.get('X-Macro-Token') != TOKEN:
            return self.reply({'error': 'Request origin or session token rejected'}, 403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            limit = (
                200000 if path == '/api/technical-analysis'
                else FEED_MAX_INPUT_BYTES if path == '/api/feed'
                else 20000 if path == '/api/workspace'
                else 4096
            )
            if not 0 <= length <= limit:
                return self.reply({'error': 'Request too large'}, 413)
            body = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(body, dict):
                raise ValueError('Invalid request')
        except (ValueError, TypeError):
            return self.reply({'error': 'Invalid JSON request'}, 400)

        if path == '/api/event-research':
            from economic_calendar import research as run_calendar_research
            event_id = body.get('eventId')
            force = bool(body.get('force'))
            if not isinstance(event_id, str) or not re.fullmatch(r'[a-f0-9]{24}', event_id):
                return self.reply({'error': 'Invalid calendar event.'}, 400)

            def run_event_research():
                import economic_calendar as ec_mod
                stage_rank = {'init': 1, 'indicators': 1, 'crawl': 2, 'nowcast': 3, 'engine': 3, 'verify': 4, 'save': 4}
                original_emit = ec_mod._stream_emit

                def emit_with_progress(stage, msg, **kwargs):
                    set_job_progress(stage_rank.get(str(stage), 2), 4, str(msg or '')[:80])
                    # Keep stderr stream optional; progress is exposed via /api/status.

                ec_mod._stream_emit = emit_with_progress
                try:
                    set_job_progress(0, 4, 'Loading calendar')
                    report = run_calendar_research(event_id, str(OUT / 'current.json'), force=force)
                    set_job_progress(4, 4, 'Saved')
                    return {'research': report}
                finally:
                    ec_mod._stream_emit = original_emit

            if WEB_MODE:
                if not begin_background_job('research', run_event_research):
                    return self.reply({'error': 'Another analysis or refresh is running.'}, 409)
                return self.reply({'accepted': True, 'job': 'research', 'eventId': event_id}, 202)

            if not LOCK.acquire(blocking=False):
                return self.reply({'error': 'Another analysis or refresh is running.'}, 409)
            try:
                return self.reply(run_event_research())
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            except Exception as error:
                warn('serve_dashboard research', error)
                return self.reply({'error': 'The calendar service is unavailable or timed out. Please try again.'}, 503)
            finally:
                LOCK.release()
        if path == '/api/event-analysis/export':
            from analysis_export import export_analysis
            event_id = body.get('eventId')
            export_format = body.get('format')
            if not isinstance(event_id, str) or not re.fullmatch(r'[a-f0-9]{24}', event_id):
                return self.reply({'error': 'Invalid calendar event.'}, 400)
            if export_format not in ('xlsx', 'pdf'):
                return self.reply({'error': 'Choose Excel or PDF for the export.'}, 400)
            try:
                result = export_analysis(event_id, export_format)
                return self.reply(result['data'], mime=result['mime'], filename=result['filename'])
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            except Exception as error:
                warn('serve_dashboard', error)
                return self.reply({'error': 'The analysis could not be exported. Please try again.'}, 503)
        if path == '/api/feed':
            import subprocess
            from feed_runner import run
            try:
                return self.reply(run(body.get('name'), body.get('args'), body.get('input')))
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            except (subprocess.TimeoutExpired, OSError) as error:
                warn('serve_dashboard feed', error)
                return self.reply({'error': 'Feed is unavailable or timed out.'}, 503)
        if path == '/api/workspace':
            from workspace import write
            try:
                return self.reply(write(body, [s['id'] for s in current()['series']]))
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            except OSError:
                return self.reply({'error': 'Workspace could not be saved.'}, 503)
        if path == '/api/gold-market-data':
            from gold_market_data import fetch_gold
            try:
                return self.reply({'market': fetch_gold(body.get('timeframe'))})
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
        if path == '/api/technical-analysis':
            from technical_analysis import analyze
            if not LOCK.acquire(blocking=False):
                return self.reply({'error': 'Another analysis or refresh is running.'}, 409)
            try:
                return self.reply({'analysis': analyze(body)})
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            finally:
                LOCK.release()
        if path == '/api/accuracy/actual':
            from accuracy import record_actual, report
            try:
                record_actual(body.get('eventId'), body.get('actual', ''), body.get('sourceUrl', ''))
                return self.reply(report())
            except (ValueError, TypeError) as error:
                return self.reply({'error': str(error)}, 400)
        if path == '/api/gold-bias/freeze':
            from app_accuracy import freeze_gold_bias
            try:
                row = freeze_gold_bias(payload=body)
                return self.reply({'success': True, 'row': row})
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            except Exception as error:
                warn('serve_dashboard', error)
                return self.reply({'error': 'Gold bias could not be frozen.'}, 503)
        if path not in ('/api/refresh', '/api/forecast'):
            return self.reply({'error': 'Not found'}, 404)

        # Web mode: run long jobs in the background so Cloudflare/browsers are not held open.
        if WEB_MODE:
            if path == '/api/refresh':
                def refresh_job():
                    data = refresh(progress=set_job_progress)
                    _with_vintages(data, fetch=True)
                    try:
                        from build_dashboard import render
                        render(data)
                    except Exception as error:
                        warn('vintages render', error)
                if not begin_background_job('refresh', refresh_job):
                    return self.reply({'error': 'A refresh or forecast is already running. Please wait.'}, 409)
                return self.reply({'accepted': True, 'job': 'refresh'}, 202)
            def forecast_job():
                set_job_progress(0, 1, 'Generating forecast')
                result = generate(current())
                result.pop('input', None)
                set_job_progress(1, 1, 'Done')
            if not begin_background_job('forecast', forecast_job):
                return self.reply({'error': 'A refresh or forecast is already running. Please wait.'}, 409)
            return self.reply({'accepted': True, 'job': 'forecast'}, 202)

        if not LOCK.acquire(blocking=False):
            return self.reply({'error': 'A refresh or forecast is already running. Please wait.'}, 409)
        try:
            if path == '/api/refresh':
                data = refresh()
                _with_vintages(data, fetch=True)
                try:
                    from build_dashboard import render
                    render(data)
                except Exception as error:
                    warn('vintages render', error)
                return self.reply({'data': data})
            result = generate(current())
            result.pop('input', None)
            return self.reply({'forecast': result})
        except ValueError as e:
            return self.reply({'error': str(e)}, 400)
        except Exception as error:
            warn('serve_dashboard', error)
            return self.reply({
                'error': 'The operation failed. Previous data was preserved. Retry or check the local server setup.'
            }, 500)
        finally:
            LOCK.release()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=SERVER_PORT)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    if args.open:
        import webbrowser
        from http_util import open_url
        try:
            with open_url(f'http://{SERVER_HOST}:{args.port}/api/status', timeout=1) as response:
                running = json.load(response)
            if 'csrf' in running and 'keyConfigured' in running:
                webbrowser.open(f'http://{SERVER_HOST}:{args.port}')
                raise SystemExit(0)
        except (OSError, ValueError):
            pass
    bind_host = os.environ.get('MACRO_BIND_HOST') or SERVER_HOST
    server = ThreadingHTTPServer((bind_host, args.port), Handler)
    start_live_refresh_loop()
    print(f'Macro Observatory: http://127.0.0.1:{args.port}', flush=True)
    if args.open:
        import webbrowser
        threading.Timer(.5, lambda: webbrowser.open(f'http://{SERVER_HOST}:{args.port}')).start()
    server.serve_forever()
