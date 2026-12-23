"""Compatibility shim: the module lives in py/macro_terminal/models/release_tape.py."""
import sys
from pathlib import Path

_PY = str(Path(__file__).resolve().parents[1] / 'py')
if _PY not in sys.path:
    sys.path.insert(0, _PY)

import macro_terminal.models.release_tape as _module  # noqa: E402

sys.modules[__name__] = _module
