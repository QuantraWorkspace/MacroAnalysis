"""Read a single named value from the environment or the git-ignored project .env. Never logs values."""
import os
import shlex

from config import ENV_FILE


def env_value(name, env_file=None):
    if os.environ.get(name):
        return os.environ[name]
    path = env_file or ENV_FILE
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
