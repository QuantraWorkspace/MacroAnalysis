"""Macro Terminal Python backend package (migrating out of scripts/; see scripts/*.py shims)."""
import os as _os

# The app was formerly "Kairos": KAIROS_* environment variables still work as fallbacks for MACRO_TERMINAL_*.
for _key, _value in list(_os.environ.items()):
    if _key.startswith('KAIROS_'):
        _os.environ.setdefault('MACRO_TERMINAL_' + _key[len('KAIROS_'):], _value)
