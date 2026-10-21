#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/python ] || [ ! -d frontend/node_modules ]; then
  echo '请先运行 make setup' >&2
  exit 1
fi
.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 &
cad_backend_pid=$!
(cd frontend && exec npm run dev -- --host 127.0.0.1) &
cad_frontend_pid=$!
trap 'kill "$cad_backend_pid" "$cad_frontend_pid" 2>/dev/null || true' EXIT INT TERM
echo '编辑器 http://127.0.0.1:5173 · API http://127.0.0.1:8000/docs'
wait "$cad_backend_pid"

