"""Compatibility shim: the module now lives in py/macro_terminal/core/series_registry.py.
`import series_registry` returns that same module object, so attribute patches in tests and callers still apply."""
import sys
from pathlib import Path

_PY = str(Path(__file__).resolve().parents[1] / 'py')
if _PY not in sys.path:
    sys.path.insert(0, _PY)

import macro_terminal.core.series_registry as _module  # noqa: E402

sys.modules[__name__] = _module
