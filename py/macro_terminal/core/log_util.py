"""Logging for the python backend.

warn(): stderr line for best-effort steps (several scripts print JSON on stdout for the Electron app, so nothing
here ever writes to stdout). install(): rotating file log at config.LOG_FILE with levels, plus a sys.excepthook that
records uncaught exceptions before the default handler prints them. Secrets in URLs are masked.
"""
import importlib
import logging
import os
from logging.handlers import RotatingFileHandler
import re
import sys

_SECRET = re.compile(r'((?:api_key|key|token|password)=|Bearer\s+)[^&\s"\']+', re.I)
_installed = False
# Defaults for callers that do not pass settings; config passes its own values (the same numbers) on import.
DEFAULT_MAX_BYTES = 1_000_000
DEFAULT_BACKUPS = 3
DEFAULT_LOG_FILE = None        # config.LOG_FILE, registered by config when it loads


class _Mask(logging.Filter):
    def filter(self, record):
        record.msg = _SECRET.sub(r'\1***', record.getMessage())
        record.args = None
        return True


def logger(name='macro_terminal'):
    return logging.getLogger(name)


def _default_log_file():
    """config.LOG_FILE. config registers it when it loads; if config has not loaded yet, load it now. Loaded with
    importlib at call time (not an import statement), so the module graph stays one-way: config -> log_util."""
    if DEFAULT_LOG_FILE is None:
        importlib.import_module(f'{__package__}.config')
    return DEFAULT_LOG_FILE


def install(log_file=None, level=None, max_bytes=None, backups=None):
    """Idempotent. Never raises: logging must not break a feed script. config calls this with LOG_FILE and its settings."""
    global _installed
    if _installed:
        return logger()
    try:
        path = log_file or _default_log_file()
        if _installed:              # loading config just now already installed the same log file
            return logger()
        path.parent.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(path, maxBytes=max_bytes or DEFAULT_MAX_BYTES, backupCount=backups or DEFAULT_BACKUPS, encoding='utf-8')
        h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s [%(process)d] %(message)s'))
        h.addFilter(_Mask())
        root = logger()
        root.setLevel(getattr(logging, (level or os.environ.get('MACRO_TERMINAL_LOG_LEVEL', 'INFO')).upper(), logging.INFO))
        root.addHandler(h)
        root.propagate = False
        prev = sys.excepthook

        def hook(etype, value, tb):
            if not issubclass(etype, KeyboardInterrupt):
                root.critical('uncaught %s in %s', etype.__name__, ' '.join(sys.argv[:2]), exc_info=(etype, value, tb))
            prev(etype, value, tb)
        sys.excepthook = hook
        _installed = True
    except Exception as e:  # noqa: BLE001
        print(f'[macro-terminal] logging setup failed: {type(e).__name__}: {e}', file=sys.stderr)
    return logger()


def warn(context, error):
    print(f'[macro-terminal] {context}: {type(error).__name__}: {error}', file=sys.stderr)
    try:
        logger().warning('%s: %s: %s', context, type(error).__name__, error)
    except Exception:  # noqa: BLE001
        pass
