"""API keys in the macOS keychain (`security` CLI), with the environment and .env as fallbacks.

CLI (JSON on stdin): secrets_store.py status | set {name, value} | delete {name}
Only names in config.MANAGED_KEYS are accepted. Values are never printed or logged; status reports the source only.
"""
import json
import os
import shlex
import subprocess
import sys

from .config import ENV_FILE, KEYCHAIN_SERVICE, LEGACY_KEYCHAIN_SERVICE, MANAGED_KEYS, SEED_ENV_FILE
from .env_file import env_file_value

SECURITY = '/usr/bin/security'


def available():
    if os.environ.get('MACRO_TERMINAL_NO_KEYCHAIN') == '1':          # CI / tests: never touch the user's keychain
        return False
    return sys.platform == 'darwin'


def _run(args, check=False):
    return subprocess.run([SECURITY, *args], capture_output=True, text=True, timeout=10, check=check)


def _keychain_find(service, name):
    try:
        r = _run(['find-generic-password', '-s', service, '-a', name, '-w'])
    except (OSError, subprocess.SubprocessError):
        return ''
    return r.stdout.strip() if r.returncode == 0 else ''


def keychain_get(name):
    if not available() or name not in MANAGED_KEYS:
        return ''
    value = _keychain_find(KEYCHAIN_SERVICE, name)
    if value:
        return value
    # Saved under the app's former name: copy it to the current service (the old item is kept as a backup).
    value = _keychain_find(LEGACY_KEYCHAIN_SERVICE, name)
    if value:
        try:
            keychain_set(name, value)
        except ValueError:
            pass
    return value


def clean_value(name, value):
    if name not in MANAGED_KEYS:
        raise ValueError('Unknown key name.')
    value = (value or '').strip()
    if not value or len(value) > 512 or any(c in value for c in '\r\n'):
        raise ValueError('Key value is empty, too long or contains a line break.')
    return value


def keychain_set(name, value):
    value = clean_value(name, value)
    if not available():
        raise ValueError('The macOS keychain is not available on this system; put the key in .env instead.')
    # -U updates an existing item. The value is passed as an argument to /usr/bin/security (local process only).
    r = _run(['add-generic-password', '-U', '-s', KEYCHAIN_SERVICE, '-a', name, '-l', f'Macro Terminal {name}', '-w', value])
    if r.returncode != 0:
        raise ValueError('Keychain refused the update.')


def keychain_delete(name):
    if name not in MANAGED_KEYS or not available():
        return False
    _run(['delete-generic-password', '-s', LEGACY_KEYCHAIN_SERVICE, '-a', name])   # so the old copy cannot resurface
    return _run(['delete-generic-password', '-s', KEYCHAIN_SERVICE, '-a', name]).returncode == 0


def _env_file_write(name, value=None):
    """Replace one key's line in .env, or drop it when value is None; every other line stays as it is."""
    lines = ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []
    lines = [ln for ln in lines if ln.strip().removeprefix('export ').partition('=')[0].strip() != name]
    if value is not None:
        lines.append(f'{name}={shlex.quote(value)}')
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    ENV_FILE.write_text('\n'.join(lines) + '\n' if lines else '')


def save_key(name, value):
    """Keychain where there is one (macOS); otherwise .env, the only store on Windows."""
    if available():
        keychain_set(name, value)
    else:
        _env_file_write(name, clean_value(name, value))


def remove_key(name):
    if available():
        return keychain_delete(name)
    if name in MANAGED_KEYS:
        _env_file_write(name)
    return True


def _in_env_file(name):
    if env_file_value(name, ENV_FILE):
        return True
    return not ENV_FILE.exists() and SEED_ENV_FILE.exists() and bool(env_file_value(name, SEED_ENV_FILE))


def status():
    import os
    rows = []
    for name, purpose in MANAGED_KEYS.items():
        src = 'keychain' if keychain_get(name) else 'environment' if os.environ.get(name) else '.env' if _in_env_file(name) else None
        rows.append(dict(name=name, purpose=purpose, set=bool(src), source=src))
    return dict(keychain=available(), service=KEYCHAIN_SERVICE, keys=rows,
                note='Lookup order: keychain, environment, .env. Values are never shown.')


def main(argv, stdin):
    cmd = argv[1] if len(argv) > 1 else 'status'
    body = json.loads(stdin or '{}') if cmd != 'status' else {}
    if cmd == 'set':
        save_key(body.get('name'), body.get('value'))
    elif cmd == 'delete':
        remove_key(body.get('name'))
    elif cmd != 'status':
        raise ValueError('Unknown command.')
    return status()


if __name__ == '__main__':
    try:
        print(json.dumps(main(sys.argv, sys.stdin.read() if len(sys.argv) > 1 and sys.argv[1] != 'status' else '')))
    except ValueError as e:
        print(json.dumps(dict(error=str(e), **status())))
