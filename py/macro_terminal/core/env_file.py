"""Read one named value from the git-ignored .env file (shell-style quoting). Never logs values.
Leaf module: env_util and secrets_store both use it, so neither has to import the other for it."""
import shlex

from . import config as _cfg


def env_file_value(name, path=None):
    if path is None:
        path = _cfg.ENV_FILE if _cfg.ENV_FILE.exists() or not _cfg.SEED_ENV_FILE.exists() else _cfg.SEED_ENV_FILE
    if not path.exists():
        return ''
    for line in path.read_text(encoding='utf-8').splitlines():
        key, sep, value = line.strip().removeprefix('export ').partition('=')
        if sep and key.strip() == name:
            try:
                parts = shlex.split(value, comments=True)
            except ValueError:
                return ''
            return parts[0] if parts else ''
    return ''
