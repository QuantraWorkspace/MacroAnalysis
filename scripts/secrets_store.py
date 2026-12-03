"""Compatibility shim: the module now lives in py/macro_terminal/core/secrets_store.py.
`import secrets_store` returns that same module object, so attribute patches in tests and callers still apply."""
import sys
from pathlib import Path

_PY = str(Path(__file__).resolve().parents[1] / 'py')
if _PY not in sys.path:
    sys.path.insert(0, _PY)

if __name__ == '__main__':
    import runpy
    runpy.run_module('macro_terminal.core.secrets_store', run_name='__main__')
else:
    import macro_terminal.core.secrets_store as _module
    sys.modules[__name__] = _module
