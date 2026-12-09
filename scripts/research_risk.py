"""Compatibility shim for the Research & Risk Engine."""
import sys
from pathlib import Path

_PY = str(Path(__file__).resolve().parents[1] / 'py')
if _PY not in sys.path:
    sys.path.insert(0, _PY)

if __name__ == '__main__':
    import runpy
    runpy.run_module('macro_terminal.models.research_risk', run_name='__main__')
else:
    import macro_terminal.models.research_risk as _module
    sys.modules[__name__] = _module
