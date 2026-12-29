#!/usr/bin/env bash
# Starts the backend and the frontend together. Ctrl+C stops both.
cd "$(dirname "$0")" || exit 1
pkill -f "uvicorn app.main:app" 2>/dev/null
pkill -f "node_modules/.bin/vite" 2>/dev/null
sleep 1
trap 'kill 0' EXIT
(cd backend && exec .venv/bin/python -m uvicorn app.main:app --reload --port 8000) &
(cd frontend && exec npm run dev) &
wait
