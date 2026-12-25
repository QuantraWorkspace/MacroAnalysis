"""Production web entry for Cloud Run: password-gated Macro Terminal."""
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def hydrate_runtime_env():
    """Copy mounted Secret Manager env file into /app/.env so llm_client + FRED see all keys."""
    src = Path(os.environ.get('MACRO_RUNTIME_ENV_FILE') or '/var/secrets/macro.env')
    if not src.is_file():
        return
    text = src.read_text(encoding='utf-8')
    (ROOT / '.env').write_text(text, encoding='utf-8')
    for line in text.splitlines():
        raw = line.strip().removeprefix('export ').strip()
        if not raw or raw.startswith('#') or '=' not in raw:
            continue
        key, _, value = raw.partition('=')
        key = key.strip()
        if not key or key in os.environ:
            continue
        try:
            parts = shlex.split(value, comments=True)
        except ValueError:
            continue
        if parts:
            os.environ[key] = parts[0]


def seed_cache_files():
    """Copy baked seed payloads into .local/cache so Cloudflare-facing feeds never cold-build."""
    from datetime import datetime, timezone
    import json
    import shutil

    cache_dir = ROOT / '.local' / 'cache'
    cache_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')

    def hydrate(seed: Path, dest: Path, refresh_stamp=False):
        if not seed.is_file():
            return
        if dest.is_file() and not refresh_stamp:
            return
        if refresh_stamp and seed.suffix == '.json':
            try:
                data = json.loads(seed.read_text(encoding='utf-8'))
                if isinstance(data, dict) and 'payload' in data:
                    data = {**data, 'savedAt': now}
                    dest.write_text(json.dumps(data, allow_nan=False), encoding='utf-8')
                    return
            except (OSError, ValueError, TypeError):
                pass
        shutil.copy2(seed, dest)

    # Keep seed timestamps honest so a baked book cannot look fresh after boot.
    hydrate(ROOT / 'data' / 'seed' / 'fx-scorecards.json', cache_dir / 'fx-scorecards.json', refresh_stamp=False)
    for name in (
        'fed', 'gold-daily-gcf',
        'gold-bias-v2', 'liquidity', 'gold-drivers', 'cross-asset',
        'event-reactions',
    ):
        hydrate(ROOT / 'data' / 'seed' / f'{name}.json', cache_dir / f'{name}.json', refresh_stamp=False)

    cross_seed = ROOT / 'data' / 'seed' / 'cross'
    if cross_seed.is_dir():
        for src in cross_seed.glob('cross-*.json'):
            hydrate(src, cache_dir / src.name)

    alfred_seed = ROOT / 'data' / 'seed' / 'alfred'
    if alfred_seed.is_dir():
        for src in alfred_seed.glob('alfred-first-v3-*.json'):
            hydrate(src, cache_dir / src.name, refresh_stamp=False)

    desk_seed = ROOT / 'data' / 'seed' / 'desk-px'
    if desk_seed.is_dir():
        for src in desk_seed.glob('desk-px-*.json'):
            hydrate(src, cache_dir / src.name, refresh_stamp=False)

    # Last-good official FX series, so a 503 from ABS/BIS/ECB can still show the prior print.
    fx_seed = ROOT / 'data' / 'seed' / 'fx'
    if fx_seed.is_dir():
        for src in fx_seed.glob('fx-*.json'):
            hydrate(src, cache_dir / src.name, refresh_stamp=False)


def main():
    os.environ.setdefault('MACRO_WEB_MODE', '1')
    os.environ.setdefault('MACRO_PUBLIC_HOSTS', 'macro.finhubkh.com')
    os.environ.setdefault('MACRO_BIND_HOST', '0.0.0.0')
    hydrate_runtime_env()
    seed_cache_files()

    scripts = str(ROOT / 'scripts')
    if scripts not in sys.path:
        sys.path.insert(0, scripts)

    import serve_dashboard as server

    port = int(os.environ.get('PORT') or os.environ.get('MACRO_PORT') or server.SERVER_PORT)
    host = os.environ.get('MACRO_BIND_HOST') or '0.0.0.0'
    if not (os.environ.get('MACRO_SITE_PASSWORD') or '').strip():
        raise SystemExit('MACRO_SITE_PASSWORD is required in web mode.')
    httpd = server.ThreadingHTTPServer((host, port), server.Handler)
    server.start_live_refresh_loop()
    print(f'Macro Terminal web: http://{host}:{port} hosts={server.public_hosts()}', flush=True)
    httpd.serve_forever()


if __name__ == '__main__':
    main()
