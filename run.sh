#!/usr/bin/env bash
# One command: set up, start the mock accounting API, process invoices, then review.
#   ./run.sh            process new invoices, then open the review screen (http://localhost:8765)
#   ./run.sh <command>  pass a command through, e.g. ./run.sh status
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
API_URL=${ACCOUNTING_API_URL:-http://localhost:8080}

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. The 12 samples run from the committed cache;"
  echo "set GEMINI_API_KEY in .env to read new invoices."
fi

if [ ! -d .venv ]; then
  echo "Creating virtual environment..."
  "$PY" -m venv .venv
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements.txt
fi

API_PID=""
cleanup() { if [ -n "$API_PID" ]; then kill "$API_PID" 2>/dev/null || true; fi; }
trap cleanup EXIT

if ! curl -fsS "$API_URL/health" >/dev/null 2>&1; then
  echo "Starting mock accounting API..."
  mkdir -p data
  .venv/bin/python accounting_api.py > data/accounting_api.log 2>&1 &
  API_PID=$!
  for _ in $(seq 1 20); do
    curl -fsS "$API_URL/health" >/dev/null 2>&1 && break
    sleep 0.25
  done
fi

if [ $# -eq 0 ]; then
  .venv/bin/python -m intake process
  .venv/bin/python -m intake web
else
  .venv/bin/python -m intake "$@"
fi
