#!/bin/zsh
cd -- "$(dirname -- "$0")"
echo "Building Macro Terminal web UI..."
npm run build || exit 1
echo "Opening http://127.0.0.1:8765 ..."
python3 scripts/serve_dashboard.py --open
