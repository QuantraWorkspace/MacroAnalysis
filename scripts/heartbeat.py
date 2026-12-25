"""Backend heartbeat for the desktop app: python starts, the project imports, the data dir is writable.
Prints one JSON line {ok, python, version, checks}. Never touches the network."""
import json
import sys


def report():
    checks = {}
    try:
        import config
        config.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        probe = config.LOCAL_DIR / '.heartbeat'
        probe.write_text('ok')
        checks['dataDir'] = True
        import database  # noqa: F401  - core module imports cleanly
        checks['imports'] = True
        return dict(ok=True, python=sys.executable, version=sys.version.split()[0], checks=checks)
    except Exception as e:  # noqa: BLE001
        return dict(ok=False, python=sys.executable, error=f'{type(e).__name__}: {e}', checks=checks)


def main():
    out = report()
    print(json.dumps(out))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
