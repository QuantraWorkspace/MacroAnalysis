"""Compatibility shim: the module now lives in py/macro_terminal/sources/event_parsing.py.
`import event_parsing` returns that same module object, so attribute patches in tests and callers still apply;
running this file runs the module as __main__."""
import sys
from pathlib import Path

_PY = str(Path(__file__).resolve().parents[1] / 'py')
if _PY not in sys.path:
    sys.path.insert(0, _PY)

if __name__ == '__main__':
    import runpy
    runpy.run_module('macro_terminal.sources.event_parsing', run_name='__main__')
else:
    import macro_terminal.sources.event_parsing as _module
    sys.modules[__name__] = _module
