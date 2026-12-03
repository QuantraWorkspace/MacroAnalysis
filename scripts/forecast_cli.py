"""Generate a forecast from the current snapshot for the Electron main process.

Usage: python3 forecast_cli.py <fallback-data-json>
Prints one line "__MACRO_TERMINAL_JSON__<json>" so callers never depend on other stdout noise.
"""
import json
import sys

MARKER = '__MACRO_TERMINAL_JSON__'


def main(argv):
    from database import get_macro_snapshot
    from forecast import generate
    data = get_macro_snapshot('current')
    if not data:
        with open(argv[1]) as f:
            data = json.load(f)
    print(MARKER + json.dumps(generate(data)))


if __name__ == '__main__':
    main(sys.argv)
