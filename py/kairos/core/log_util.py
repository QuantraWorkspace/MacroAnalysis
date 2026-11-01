"""Logging for the python backend.

warn(): stderr line for best-effort steps (several scripts print JSON on stdout for the Electron app, so nothing
here ever writes to stdout). install(): rotating file log at config.LOG_FILE with levels, plus a sys.excepthook that
records uncaught exceptions before the default handler prints them. Secrets in URLs are masked.
"""
import logging
from logging.handlers import RotatingFileHandler
import re
import sys

_SECRET = re.compile(r'((?:api_key|key|token|password)=)[^&\s"\']+', re.I)
_installed = False


class _Mask(logging.Filter):
    def filter(self, record):
        record.msg = _SECRET.sub(r'\1***', record.getMessage())
        record.args = None
        return True


def logger(name='kairos'):
    return logging.getLogger(name)


def install(log_file=None, level=None, max_bytes=None, backups=None):
    """Idempotent. Never raises: logging must not break a feed script."""
    global _installed
    if _installed:
        return logger()
    try:
        from .config import LOG_BACKUPS, LOG_FILE, LOG_LEVEL, LOG_MAX_BYTES
        path = log_file or LOG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(path, maxBytes=max_bytes or LOG_MAX_BYTES, backupCount=backups or LOG_BACKUPS, encoding='utf-8')
        h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s [%(process)d] %(message)s'))
        h.addFilter(_Mask())
        root = logger()
        root.setLevel(getattr(logging, (level or LOG_LEVEL).upper(), logging.INFO))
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
        print(f'[kairos] logging setup failed: {type(e).__name__}', file=sys.stderr)
    return logger()


def warn(context, error):
    print(f'[kairos] {context}: {type(error).__name__}: {error}', file=sys.stderr)
    try:
        logger().warning('%s: %s: %s', context, type(error).__name__, error)
    except Exception:  # noqa: BLE001
        pass
