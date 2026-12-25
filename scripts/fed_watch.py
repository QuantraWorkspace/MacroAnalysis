"""Compatibility shim: the module now lives in py/macro_terminal/sources/fed_watch.py.
`import fed_watch` returns that same module object, so attribute patches in tests and callers still apply."""
import sys
from pathlib import Path

_PY = str(Path(__file__).resolve().parents[1] / 'py')
if _PY not in sys.path:
    sys.path.insert(0, _PY)

import macro_terminal.sources.fed_watch as _module  # noqa: E402

sys.modules[__name__] = _module
