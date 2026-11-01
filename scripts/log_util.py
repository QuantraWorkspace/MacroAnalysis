"""Stderr warnings for best-effort steps, so swallowed failures are still visible.

Writes to stderr only: several scripts print JSON on stdout for the Electron app.
"""
import sys


def warn(context, error):
    print(f'[kairos] {context}: {type(error).__name__}: {error}', file=sys.stderr)
