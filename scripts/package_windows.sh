#!/bin/bash
# Build an unsigned Windows x64 installer (electron-builder NSIS), on a Mac or on the release workflow's Windows runner.
# It carries its own CPython, the requirements.txt packages and a clean copy of the project, so the target PC needs no
# Node, Python or repo. The copy is built from tracked and new unignored files only: .env, .local and data/quantra.db
# cannot reach it. User data lives in the per-user app data folder (macro-terminal-project.json "userData").
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONUTF8=1
PY_RELEASE=20261026
PY_ASSET="cpython-3.12.16+$PY_RELEASE-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PY_RELEASE"
WIN=packaging/generated/win
# Build machine's interpreter with requirements.txt installed: runs the build and fetches the Windows wheels
PY="${MACRO_TERMINAL_PYTHON:-${KAIROS_PYTHON:-}}"
if [ -z "$PY" ]; then for c in /usr/local/bin/python3 /opt/homebrew/bin/python3 "$(command -v python3)"; do
  if [ -x "$c" ] && "$c" -c "import openpyxl" 2>/dev/null; then PY="$c"; break; fi; done; fi
[ -n "$PY" ] || { echo "no python3 with requirements.txt installed; set MACRO_TERMINAL_PYTHON" >&2; exit 1; }

rm -rf "$WIN/src" "$WIN/macro-terminal" "$WIN/python"
mkdir -p "$WIN/src" "$WIN/macro-terminal/electron" "$WIN/download"

# Windows CPython, checksum-verified. On a Mac it is only unpacked, never run.
curl -fsSL -o "$WIN/download/SHA256SUMS" "$PY_URL/SHA256SUMS"
[ -f "$WIN/download/$PY_ASSET" ] || curl -fsSL -o "$WIN/download/$PY_ASSET" "$PY_URL/${PY_ASSET//+/%2B}"
SHA256="$(command -v sha256sum || echo 'shasum -a 256')"
(cd "$WIN/download" && grep -F " $PY_ASSET" SHA256SUMS | $SHA256 -c -)
tar -xzf "$WIN/download/$PY_ASSET" -C "$WIN"
# tzdata is named here too: the marker in requirements.txt is evaluated for the build machine, not for the target
"$PY" -m pip install -q --target "$WIN/python/Lib/site-packages" --platform win_amd64 --python-version 3.12 \
  --implementation cp --only-binary=:all: -r requirements.txt tzdata

# Clean build: electron/ui/index.html embeds local data, so it must not come from this working tree.
# src sits inside the repo, so its npm scripts find the tools in the repo's node_modules.
git ls-files -co --exclude-standard -z | tar --null -T - -cf - | tar -xf - -C "$WIN/src"
(cd "$WIN/src" && npm run build:scripts && npm run build:electron && npm run build:renderer && "$PY" scripts/build_dashboard.py)

cp -R "$WIN/src/scripts" "$WIN/src/py" "$WIN/src/data" "$WIN/src/assets" "$WIN/macro-terminal/"
cp -R "$WIN/src/electron/ui" "$WIN/macro-terminal/electron/ui"
find "$WIN/macro-terminal" \( -name '*.ts' -o -name 'test_*.py' -o -name 'conftest.py' -o -name 'quantra.db*' \) -delete
find "$WIN/macro-terminal" -name '__pycache__' -type d -prune -exec rm -rf {} +

# Private build only (MACRO_TERMINAL_BUNDLE_ENV=1): ships this machine's .env as seed.env, which the app copies into the user's
# data folder on first run. Anyone with the installer can read the keys, so it is named -private; never publish it.
EXTRA=()
if [ "${MACRO_TERMINAL_BUNDLE_ENV:-${KAIROS_BUNDLE_ENV:-}}" = 1 ]; then
  [ -f .env ] || { echo "MACRO_TERMINAL_BUNDLE_ENV=1 but there is no .env" >&2; exit 1; }
  cp .env "$WIN/macro-terminal/seed.env"
  EXTRA=('-c.nsis.artifactName=MacroTerminal-Setup-${version}-private.exe')
fi

printf '{\n  "projectDir": "macro-terminal",\n  "python": "python/python.exe",\n  "userData": true\n}\n' > packaging/generated/macro-terminal-project.json
npm run build:electron
CSC_IDENTITY_AUTO_DISCOVERY=false npx electron-builder --win nsis --x64 --publish never ${EXTRA[@]+"${EXTRA[@]}"} "$@"
