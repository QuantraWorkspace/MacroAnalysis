#!/bin/bash
# Build an unsigned Windows x64 installer (electron-builder NSIS), on a Mac or on the release workflow's Windows runner.
# It carries its own CPython, the requirements.txt packages and a clean copy of the project, so the target PC needs no
# Node, Python or repo. The copy is built from tracked and new unignored files only: .env, .local and data/quantra.db
# cannot reach it. User data lives in the per-user app data folder (macro-terminal-project.json "userData").
# By default .env is bundled as seed.env (copied into userData/.env on first run; set MACRO_TERMINAL_BUNDLE_ENV=0 to skip).
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONUTF8=1
PY_RELEASE=20261026
PY_ASSET="cpython-3.12.16+$PY_RELEASE-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PY_RELEASE"
WIN=packaging/generated/win
# Build machine's interpreter with openpyxl + numpy installed: runs the build and fetches the Windows wheels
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

rm -rf "$WIN/src" "$WIN/macro-terminal" "$WIN/python"
mkdir -p "$WIN/src" "$WIN/macro-terminal/electron" "$WIN/download"

# Windows CPython, checksum-verified. On a Mac it is only unpacked, never run.
[ -f "$WIN/download/SHA256SUMS" ] || curl -fsSL -o "$WIN/download/SHA256SUMS" "$PY_URL/SHA256SUMS"
[ -f "$WIN/download/$PY_ASSET" ] || curl -fsSL -o "$WIN/download/$PY_ASSET" "$PY_URL/${PY_ASSET//+/%2B}"
SHA256="$(command -v sha256sum || echo 'shasum -a 256')"
(cd "$WIN/download" && grep -F " $PY_ASSET" SHA256SUMS | $SHA256 -c -)
tar -xzf "$WIN/download/$PY_ASSET" -C "$WIN"
# tzdata is named here too: the marker in requirements.txt is evaluated for the build machine, not for the target
"$PY" -m pip install -q --target "$WIN/python/Lib/site-packages" --platform win_amd64 --python-version 3.12 \
  --implementation cp --only-binary=:all: -r requirements.txt tzdata

[ -f "$WIN/python/python.exe" ] || { echo "missing bundled Windows interpreter: $WIN/python/python.exe" >&2; exit 1; }
for pkg in numpy openpyxl reportlab tzdata; do
  [ -d "$WIN/python/Lib/site-packages/$pkg" ] || { echo "missing Windows wheel package: $pkg" >&2; exit 1; }
done

# Clean build: electron/ui/index.html embeds local data, so it must not come from this working tree.
# Isolate from host MACRO_TERMINAL_DATA_DIR / QUANTRA_DB_PATH so local DB data cannot leak into clean build.
git ls-files -co --exclude-standard -z | tar --null -T - -cf - | tar -xf - -C "$WIN/src"
(
  cd "$WIN/src"
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH npm run build:scripts
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH npm run build:electron
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH npm run build:renderer
  env -u MACRO_TERMINAL_DATA_DIR -u KAIROS_DATA_DIR -u QUANTRA_DB_PATH "$PY" scripts/build_dashboard.py
)

cp -R "$WIN/src/scripts" "$WIN/src/py" "$WIN/src/data" "$WIN/src/assets" "$WIN/macro-terminal/"
cp -R "$WIN/src/electron/ui" "$WIN/macro-terminal/electron/ui"
find "$WIN/macro-terminal" \( -name '*.ts' -o -name 'test_*.py' -o -name 'conftest.py' -o -name 'quantra.db*' \) -delete
find "$WIN/macro-terminal" -name '__pycache__' -type d -prune -exec rm -rf {} +

for req in index.html current.json dist/renderer.js style.css; do
  [ -f "$WIN/macro-terminal/electron/ui/$req" ] || { echo "missing staged UI artifact: electron/ui/$req" >&2; exit 1; }
done

if [ "$BUNDLE_ENV" != "0" ]; then
  cp .env "$WIN/macro-terminal/seed.env"
  chmod 600 "$WIN/macro-terminal/seed.env"
  "$PY" - "$WIN/macro-terminal/seed.env" <<'PYEOF'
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

printf '{\n  "projectDir": "macro-terminal",\n  "python": "python/python.exe",\n  "userData": true\n}\n' > packaging/generated/macro-terminal-project.json
npm run build:electron
CSC_IDENTITY_AUTO_DISCOVERY=false npx electron-builder --win nsis --x64 --publish never "$@"
