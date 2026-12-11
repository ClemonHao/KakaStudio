#!/bin/sh
# Foreground creative workspace: serves the bundled frontend and business API.
# Does not start the administration surface, GPU console, agent, or worker.
set -eu
ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BACKEND_DIR="$ROOT_DIR/backend"
SERVICE_HOST=${KAKA_WEB_HOST:-0.0.0.0}
SERVICE_PORT=${KAKA_WEB_PORT:-4173}
INSTALL=0
CHECK=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --install) INSTALL=1 ;;
    --check) CHECK=1 ;;
    --host|--port)
      OPTION=$1
      shift
      if [ "$#" -eq 0 ]; then echo "Missing value for $OPTION" >&2; exit 2; fi
      case "$OPTION" in --host) SERVICE_HOST=$1 ;; --port) SERVICE_PORT=$1 ;; esac ;;
    -h|--help)
      echo "Usage: bash start.sh [--install] [--check] [--host ADDRESS] [--port PORT]"
      echo "--install: create backend/.venv if missing and install locked dependencies"
      echo "--check: validate environment, assets and port without creating accounts or starting services"
      echo "Default: frontend + business API on 0.0.0.0:4173; Ctrl+C stops the process."
      exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
case "$SERVICE_PORT" in ''|*[!0-9]*) echo "Invalid port: $SERVICE_PORT" >&2; exit 2 ;; esac
if [ "$SERVICE_PORT" -lt 1 ] || [ "$SERVICE_PORT" -gt 65535 ]; then
  echo "Port must be between 1 and 65535" >&2; exit 2
fi
if [ "$INSTALL" -eq 1 ] && [ "$CHECK" -eq 1 ]; then
  echo "Use --install and --check separately; --check never installs dependencies." >&2; exit 2
fi
PYTHON_BIN="$BACKEND_DIR/.venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  if [ "$INSTALL" -ne 1 ]; then
    echo "Missing backend/.venv. Run: bash start.sh --install" >&2; exit 1
  fi
  if [ -e "$BACKEND_DIR/.venv" ] || [ -L "$BACKEND_DIR/.venv" ]; then
    echo "Existing .venv is unusable. Recreate it for this server; it will not be overwritten." >&2; exit 1
  fi
  if command -v python3.12 >/dev/null 2>&1; then BOOTSTRAP_PYTHON=python3.12; else BOOTSTRAP_PYTHON=python3; fi
  "$BOOTSTRAP_PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3,12) else "Python 3.12+ required")'
  "$BOOTSTRAP_PYTHON" -m venv "$BACKEND_DIR/.venv"
fi
"$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3,12) else "Python 3.12+ required; recreate backend/.venv")'
if [ ! -f "$BACKEND_DIR/gpu-manager/requirements.lock" ]; then
  echo "Missing shared dependency submodule. Run: git submodule update --init --recursive" >&2; exit 1
fi
if [ "$INSTALL" -eq 1 ]; then
  if ! "$PYTHON_BIN" -m pip --version >/dev/null 2>&1; then
    "$PYTHON_BIN" -m ensurepip --upgrade
  fi
  "$PYTHON_BIN" -m pip install -r "$BACKEND_DIR/requirements.txt"
fi
if "$PYTHON_BIN" -m pip --version >/dev/null 2>&1; then
  if ! "$PYTHON_BIN" -m pip check; then
    echo "Dependency check failed. Run: bash start.sh --install" >&2; exit 1
  fi
else
  echo "pip is absent; validating installed application packages with the deployment checker."
fi
if ! "$PYTHON_BIN" "$BACKEND_DIR/scripts/check-deployment.py"; then
  echo "Preflight failed. For dependencies run: bash start.sh --install" >&2; exit 1
fi
"$PYTHON_BIN" - "$SERVICE_HOST" "$SERVICE_PORT" <<'PY'
import socket
import sys
host, port = sys.argv[1], int(sys.argv[2])
try:
    with socket.create_server((host, port), family=socket.AF_INET6 if ':' in host else socket.AF_INET):
        pass
except OSError as error:
    sys.exit(f'Cannot bind {host}:{port}: {error}. Stop the old instance or choose --port.')
PY
if [ "$CHECK" -eq 1 ]; then
  echo "PASS: ready to serve frontend and business API; no services started."
  exit 0
fi
cd "$BACKEND_DIR"
umask 077
# Force the business surface even if the caller previously exported KAKA_SURFACE=gpu.
export KAKA_SURFACE=user
export KAKA_SECURE_COOKIE=${KAKA_SECURE_COOKIE:-0}
"$PYTHON_BIN" -m backend.init_admin
echo "Starting frontend + business API on $SERVICE_HOST:$SERVICE_PORT"
echo "Visit http://YOUR_SERVER_IP:$SERVICE_PORT/ (or http://127.0.0.1:$SERVICE_PORT/ locally)."
echo "Admin credentials if newly created: backend/.local/bootstrap-admin.txt"
echo "GPU manager, GPU agents and administration port are not started. Ctrl+C stops this service."
exec "$PYTHON_BIN" -m uvicorn backend.main:app --host "$SERVICE_HOST" --port "$SERVICE_PORT" --workers 1 --no-access-log
