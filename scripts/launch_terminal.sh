#!/bin/zsh

# Project root = parent of this script's directory; override with MACRO_TERMINAL_PROJECT_DIR.
PROJECT_DIR="${MACRO_TERMINAL_PROJECT_DIR:-${KAIROS_PROJECT_DIR:-${0:A:h:h}}}"

if [[ ! -d "$PROJECT_DIR" ]]; then
  osascript -e "display alert \"Macro Terminal Error\" message \"Project directory not found at $PROJECT_DIR\" as critical"
  exit 1
fi

cd "$PROJECT_DIR" || exit 1

ELECTRON_APP="$PROJECT_DIR/node_modules/electron/dist/Electron.app"

# Check if an instance is already running; if so, bring it to front
RUNNING_PID=$(pgrep -f "electron.*macro_terminal|Electron.*macro-analysis|dist/Electron.app" | head -n 1)
if [[ -n "$RUNNING_PID" ]]; then
  if [[ -d "$ELECTRON_APP" ]]; then
    open -a "$ELECTRON_APP"
  fi
  exit 0
fi

# Prefer the newest nvm/Herd Node (renderer build needs Node >= 22.6 for --experimental-strip-types)
for NVM_DIR_CANDIDATE in "$HOME/Library/Application Support/Herd/config/nvm" "$HOME/.nvm"; do
  if [[ -d "$NVM_DIR_CANDIDATE/versions/node" ]]; then
    NODE_BIN=$(ls -d "$NVM_DIR_CANDIDATE"/versions/node/*/bin 2>/dev/null | sort -V | tail -n 1)
    [[ -n "$NODE_BIN" ]] && break
  fi
done

# Load user environment
[[ -f "$HOME/.zprofile" ]] && source "$HOME/.zprofile" >/dev/null 2>&1
[[ -f "$HOME/.zshrc" ]] && source "$HOME/.zshrc" >/dev/null 2>&1

# Prioritize Python 3.12 (with openpyxl), Homebrew, and Node on PATH
export PATH="${NODE_BIN:+$NODE_BIN:}/Library/Frameworks/Python.framework/Versions/3.12/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

mkdir -p "$PROJECT_DIR/.local/logs"
LOG_FILE="$PROJECT_DIR/.local/logs/app.log"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Launching Macro Terminal..." >> "$LOG_FILE"

exec npm start >> "$LOG_FILE" 2>&1
