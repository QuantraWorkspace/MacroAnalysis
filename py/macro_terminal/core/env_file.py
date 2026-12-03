"""Read one named value from the git-ignored .env file (shell-style quoting). Never logs values.
Leaf module: env_util and secrets_store both use it, so neither has to import the other for it."""
import shlex

from .config import ENV_FILE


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
