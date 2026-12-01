#!/bin/sh
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$PROJECT_DIR"
SURFACE_NAME=${KAKA_SURFACE:-user}
SERVICE_PORT=${PORT:-4173}
umask 077
if [ -f "$PROJECT_DIR/.local/server.env" ]; then
  set -a
  . "$PROJECT_DIR/.local/server.env"
  set +a
fi
export KAKA_SURFACE="$SURFACE_NAME"
export PORT="$SERVICE_PORT"
exec "$PROJECT_DIR/.venv/bin/python" -m uvicorn backend.main:app --host 0.0.0.0 --port "$SERVICE_PORT" --no-access-log --workers 1
