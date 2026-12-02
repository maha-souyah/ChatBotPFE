#!/bin/sh
# One-command start (macOS / Linux): creates a virtual environment on the first run, then opens the app.
cd "$(dirname "$0")"
PY=python3
command -v $PY >/dev/null 2>&1 || { echo "Python 3.10+ is required: https://www.python.org/downloads/"; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "First run: installing dependencies..."
  $PY -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt || { echo "Installation failed."; exit 1; }
fi
[ -f .env ] || cp .env.example .env
PORT="${PORT:-8000}"
( sleep 2; (open "http://localhost:$PORT" || xdg-open "http://localhost:$PORT") >/dev/null 2>&1 ) &
exec .venv/bin/python web_app.py --port "$PORT" "$@"
