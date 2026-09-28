#!/bin/zsh
cd -- "$(dirname -- "$0")"
echo "Launching Global Macro Trading Terminal (Next.js)..."
npm --prefix web run dev &
SERVER_PID=$!

sleep 2
open http://localhost:3000

# Keep running until terminal closed or Ctrl+C
trap "kill $SERVER_PID 2>/dev/null" EXIT INT TERM
wait $SERVER_PID
