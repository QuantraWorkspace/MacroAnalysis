"""Read a single named value: macOS keychain (managed keys), then the environment, then the git-ignored .env.
Never logs values."""
import os
import shlex

from .config import ENV_FILE, MANAGED_KEYS


def env_file_value(name, path=None):
    path = path or ENV_FILE
    if not path.exists():
        return ''
    for line in path.read_text().splitlines():
        key, sep, value = line.strip().removeprefix('export ').partition('=')
        if sep and key.strip() == name:
            try:
                parts = shlex.split(value, comments=True)
            except ValueError:
                return ''
            return parts[0] if parts else ''
    return ''


def env_value(name, env_file=None):
    if env_file is None and name in MANAGED_KEYS:
        from .secrets_store import keychain_get
        v = keychain_get(name)
        if v:
            return v
    if os.environ.get(name):
        return os.environ[name]
    return env_file_value(name, env_file)
