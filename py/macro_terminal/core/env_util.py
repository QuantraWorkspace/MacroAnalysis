"""Read a single named value: macOS keychain (managed keys), then the environment, then the git-ignored .env.
Never logs values."""
import os

from . import secrets_store
from .config import MANAGED_KEYS
from .env_file import env_file_value  # noqa: F401 - re-exported for env_util.env_file_value callers


def env_value(name, env_file=None):
    if env_file is None and name in MANAGED_KEYS:
        v = secrets_store.keychain_get(name)   # looked up on the module so tests can patch it
        if v:
            return v
    if os.environ.get(name):
        return os.environ[name]
    return env_file_value(name, env_file)
