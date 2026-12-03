#!/bin/bash
# Build an unsigned "Macro Terminal.app" + .dmg (electron-builder). The packaged app runs the python
# scripts and data from this checkout: Resources/macro-terminal-project.json records the project dir and interpreter.
set -euo pipefail
cd "$(dirname "$0")/.."
# Interpreter that has requirements.txt installed (pyenv shims need a shell env, so resolve a real binary)
PY="${MACRO_TERMINAL_PYTHON:-${KAIROS_PYTHON:-}}"
if [ -z "$PY" ]; then for c in /usr/local/bin/python3 /opt/homebrew/bin/python3 "$(command -v python3)"; do
  if [ -x "$c" ] && "$c" -c "import requests, numpy" 2>/dev/null; then PY="$c"; break; fi; done; fi
[ -n "$PY" ] || { echo "no python3 with requirements.txt installed; set MACRO_TERMINAL_PYTHON" >&2; exit 1; }
mkdir -p packaging/generated
python3 - "$PWD" "$PY" > packaging/generated/macro-terminal-project.json <<'PYEOF'
import json, os, sys
proj, py = sys.argv[1], os.path.realpath(sys.argv[2])
prefix = [os.path.dirname(py), '/opt/homebrew/bin', '/usr/local/bin']
print(json.dumps(dict(projectDir=proj, python=py, pathPrefix=':'.join(dict.fromkeys(prefix))), indent=2))
PYEOF
npm run build
CSC_IDENTITY_AUTO_DISCOVERY=false npx electron-builder --mac dir dmg "$@"
