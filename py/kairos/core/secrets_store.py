"""API keys in the macOS keychain (`security` CLI), with the environment and .env as fallbacks.

CLI (JSON on stdin): secrets_store.py status | set {name, value} | delete {name}
Only names in config.MANAGED_KEYS are accepted. Values are never printed or logged; status reports the source only.
"""
import json
import os
import subprocess
import sys

from .config import ENV_FILE, KEYCHAIN_SERVICE, MANAGED_KEYS

SECURITY = '/usr/bin/security'


def available():
    if os.environ.get('KAIROS_NO_KEYCHAIN') == '1':          # CI / tests: never touch the user's keychain
        return False
    return sys.platform == 'darwin'


def _run(args, check=False):
    return subprocess.run([SECURITY, *args], capture_output=True, text=True, timeout=10, check=check)


def keychain_get(name):
    if not available() or name not in MANAGED_KEYS:
        return ''
    try:
        r = _run(['find-generic-password', '-s', KEYCHAIN_SERVICE, '-a', name, '-w'])
    except (OSError, subprocess.SubprocessError):
        return ''
    return r.stdout.strip() if r.returncode == 0 else ''


def keychain_set(name, value):
    if name not in MANAGED_KEYS:
        raise ValueError('Unknown key name.')
    value = (value or '').strip()
    if not value or len(value) > 512 or any(c in value for c in '\r\n'):
        raise ValueError('Key value is empty, too long or contains a line break.')
    if not available():
        raise ValueError('The macOS keychain is not available on this system; put the key in .env instead.')
    # -U updates an existing item. The value is passed as an argument to /usr/bin/security (local process only).
    r = _run(['add-generic-password', '-U', '-s', KEYCHAIN_SERVICE, '-a', name, '-l', f'Kairos {name}', '-w', value])
    if r.returncode != 0:
        raise ValueError('Keychain refused the update.')


def keychain_delete(name):
    if name not in MANAGED_KEYS or not available():
        return False
    return _run(['delete-generic-password', '-s', KEYCHAIN_SERVICE, '-a', name]).returncode == 0


def _in_env_file(name):
    from .env_util import env_file_value
    return bool(env_file_value(name, ENV_FILE))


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
        keychain_set(body.get('name'), body.get('value'))
    elif cmd == 'delete':
        keychain_delete(body.get('name'))
    elif cmd != 'status':
        raise ValueError('Unknown command.')
    return status()


if __name__ == '__main__':
    try:
        print(json.dumps(main(sys.argv, sys.stdin.read() if len(sys.argv) > 1 and sys.argv[1] != 'status' else '')))
    except ValueError as e:
        print(json.dumps(dict(error=str(e), **status())))
