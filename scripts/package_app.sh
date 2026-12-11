#!/bin/bash
# Build a self-contained unsigned "Macro Terminal.app" + .dmg (electron-builder).
# Bundles its own CPython 3.12, requirements.txt packages, a clean copy of the project (no .local or quantra.db),
# and by default .env -> seed.env (copied into userData/.env on first run; set MACRO_TERMINAL_BUNDLE_ENV=0 to skip).
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONUTF8=1

HOST_MACHINE="$(uname -m)"
case "$HOST_MACHINE" in
  arm64|aarch64) HOST_ARCH=arm64 ;;
  x86_64|amd64)  HOST_ARCH=x64 ;;
  *) echo "unsupported macOS host arch: $HOST_MACHINE" >&2; exit 1 ;;
esac

ARCH="$HOST_ARCH"
PASS_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --arm64) ARCH=arm64 ;;
    --x64)   ARCH=x64 ;;
    *)       PASS_ARGS+=("$arg") ;;
  esac
done

PY_RELEASE=20261026
case "$ARCH" in
  arm64) PY_TARGET="aarch64-apple-darwin" ;;
  x64)   PY_TARGET="x86_64-apple-darwin" ;;
esac
PY_ASSET="cpython-3.12.16+$PY_RELEASE-$PY_TARGET-install_only_stripped.tar.gz"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PY_RELEASE"
MAC=packaging/generated/mac

# Build interpreter with openpyxl + numpy installed: runs the clean staging build (and fetches wheels on cross-arch builds).
PY="${MACRO_TERMINAL_PYTHON:-${KAIROS_PYTHON:-}}"
if [ -z "$PY" ]; then for c in /usr/local/bin/python3 /opt/homebrew/bin/python3 "$(command -v python3)"; do
  if [ -x "$c" ] && "$c" -c "import openpyxl, numpy" 2>/dev/null; then PY="$c"; break; fi; done; fi
[ -n "$PY" ] || { echo "no python3 with openpyxl and numpy installed; set MACRO_TERMINAL_PYTHON" >&2; exit 1; }
"$PY" -c "import openpyxl, numpy" 2>/dev/null || { echo "selected Python ($PY) is missing openpyxl or numpy" >&2; exit 1; }

BUNDLE_ENV="${MACRO_TERMINAL_BUNDLE_ENV:-${KAIROS_BUNDLE_ENV:-1}}"
if [ "$BUNDLE_ENV" != "0" ] && [ ! -f .env ]; then
  echo "missing .env; set MACRO_TERMINAL_BUNDLE_ENV=0 only for unconfigured CI builds" >&2
  exit 1
fi

rm -rf "$MAC/src" "$MAC/macro-terminal" "$MAC/python"
mkdir -p "$MAC/src" "$MAC/macro-terminal/electron" "$MAC/download"

# Bundled macOS CPython 3.12.16, checksum-verified.
[ -f "$MAC/download/SHA256SUMS" ] || curl -fsSL -o "$MAC/download/SHA256SUMS" "$PY_URL/SHA256SUMS"
[ -f "$MAC/download/$PY_ASSET" ] || curl -fsSL -o "$MAC/download/$PY_ASSET" "$PY_URL/${PY_ASSET//+/%2B}"
SHA256="$(command -v sha256sum || echo 'shasum -a 256')"
(cd "$MAC/download" && grep -F " $PY_ASSET" SHA256SUMS | $SHA256 -c -)
tar -xzf "$MAC/download/$PY_ASSET" -C "$MAC"

if [ "$ARCH" = "$HOST_ARCH" ]; then
  "$MAC/python/bin/python3.12" -m pip install -q --no-warn-script-location -r requirements.txt
  env -u PYTHONPATH PYTHONNOUSERSITE=1 "$MAC/python/bin/python3.12" -c "import numpy, openpyxl, reportlab, sqlite3, ssl, zoneinfo"
else
  if [ "$ARCH" = "arm64" ]; then
    PLATFORMS=(--platform macosx_14_0_arm64 --platform macosx_11_0_arm64)
  else
    PLATFORMS=(--platform macosx_11_0_x86_64 --platform macosx_10_15_x86_64 --platform macosx_10_9_x86_64)
  fi
  "$PY" -m pip install -q --target "$MAC/python/lib/python3.12/site-packages" "${PLATFORMS[@]}" \
    --python-version 3.12 --implementation cp --only-binary=:all: -r requirements.txt
fi

# Clean staging build: isolate from host MACRO_TERMINAL_DATA_DIR / QUANTRA_DB_PATH so local DB data cannot leak.
git ls-files -co --exclude-standard -z | tar --null -T - -cf - | tar -xf - -C "$MAC/src"
(
  cd "$MAC/src"
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH npm run build:scripts
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH npm run build:electron
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH npm run build:renderer
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH "$PY" scripts/build_dashboard.py
)

cp -R "$MAC/src/scripts" "$MAC/src/py" "$MAC/src/data" "$MAC/src/assets" "$MAC/macro-terminal/"
cp -R "$MAC/src/electron/ui" "$MAC/macro-terminal/electron/ui"
find "$MAC/macro-terminal" \( -name '*.ts' -o -name 'test_*.py' -o -name 'conftest.py' -o -name 'quantra.db*' \) -delete
find "$MAC/macro-terminal" -name '__pycache__' -type d -prune -exec rm -rf {} +

for req in index.html current.json dist/renderer.js style.css; do
  [ -f "$MAC/macro-terminal/electron/ui/$req" ] || { echo "missing staged UI artifact: electron/ui/$req" >&2; exit 1; }
done

if [ "$BUNDLE_ENV" != "0" ]; then
  cp .env "$MAC/macro-terminal/seed.env"
  chmod 600 "$MAC/macro-terminal/seed.env"
  "$PY" - "$MAC/macro-terminal/seed.env" <<'PYEOF'
import re, sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
if not text.strip():
    raise SystemExit(f"{path} is missing or empty")

ai_patterns = (
    re.compile(r"^(GEMINI_API_KEY(?:_?\d+)?|INTELLIGENT_ENGINE_API_KEY|GOOGLE_API_KEY)$"),
    re.compile(r"^COARENA_API_KEY(?:_\d+)?$"),
    re.compile(r"^(NVIDIA_API_KEY(?:_\d+)?|NVIDIA_NIM_API_KEY)$"),
    re.compile(r"^(SEA_?LION_API_KEY(?:_?\d+)?)$"),
)

non_empty_keys = []
ai_keys = []
for raw in text.splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    if line.startswith("export "):
        line = line[7:].lstrip()
    key, val = line.split("=", 1)
    key = key.strip()
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        val = val[1:-1].strip()
    if not key or not val:
        continue
    non_empty_keys.append(key)
    if any(p.match(key) for p in ai_patterns):
        ai_keys.append(key)

if not non_empty_keys:
    raise SystemExit(f"{path} has no non-empty key entries")
if not ai_keys:
    raise SystemExit(f"{path} has no recognized non-empty AI API key")
print(f"Validated {path.name}: {len(non_empty_keys)} entries; AI keys: {', '.join(sorted(set(ai_keys)))}")
PYEOF
fi

printf '{\n  "projectDir": "macro-terminal",\n  "python": "python/bin/python3.12",\n  "userData": true\n}\n' > packaging/generated/macro-terminal-project.json
npm run build:electron
CSC_IDENTITY_AUTO_DISCOVERY=false npx electron-builder --mac dir dmg --"$ARCH" ${PASS_ARGS[@]+"${PASS_ARGS[@]}"}
