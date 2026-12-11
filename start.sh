#!/bin/sh
# Foreground creative workspace: serves the bundled frontend and business API.
# Starts creative and account administration surfaces; no GPU console, agent, or worker.
set -eu
ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BACKEND_DIR="$ROOT_DIR/backend"
SERVICE_HOST=${KAKA_WEB_HOST:-0.0.0.0}
SERVICE_PORT=${KAKA_WEB_PORT:-4173}
ADMIN_HOST=${KAKA_ADMIN_HOST:-127.0.0.1}
ADMIN_PORT=${KAKA_ADMIN_PORT:-4174}
INSTALL=0
CHECK=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --install) INSTALL=1 ;;
    --check) CHECK=1 ;;
    --host|--port|--admin-host|--admin-port)
      OPTION=$1
      shift
      if [ "$#" -eq 0 ]; then echo "Missing value for $OPTION" >&2; exit 2; fi
      case "$OPTION" in
        --host) SERVICE_HOST=$1 ;; --port) SERVICE_PORT=$1 ;;
        --admin-host) ADMIN_HOST=$1 ;; --admin-port) ADMIN_PORT=$1 ;;
      esac ;;
    -h|--help)
      echo "Usage: bash start.sh [--install] [--check] [--host ADDRESS] [--port PORT] [--admin-host ADDRESS] [--admin-port PORT]"
      echo "--install: create backend/.venv if missing and install locked dependencies"
      echo "--check: validate environment, assets and port without creating accounts or starting services"
      echo "Default: creative 0.0.0.0:4173 + admin 127.0.0.1:4174; Ctrl+C stops both."
      exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
for VALUE in "$SERVICE_PORT" "$ADMIN_PORT"; do
  case "$VALUE" in ''|*[!0-9]*) echo "Invalid port: $VALUE" >&2; exit 2 ;; esac
  if [ "$VALUE" -lt 1 ] || [ "$VALUE" -gt 65535 ]; then
    echo "Port must be between 1 and 65535" >&2; exit 2
  fi
done
if [ "$SERVICE_PORT" -eq "$ADMIN_PORT" ]; then
  echo "Creative and administration ports must be different" >&2; exit 2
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
"$PYTHON_BIN" "$BACKEND_DIR/scripts/run-surfaces.py" --check \
  --host "$SERVICE_HOST" --port "$SERVICE_PORT" --admin-host "$ADMIN_HOST" --admin-port "$ADMIN_PORT"
if [ "$CHECK" -eq 1 ]; then
  echo "PASS: ready to serve creative and account administration; no services started."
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
echo "Account administration: $ADMIN_HOST:$ADMIN_PORT"
echo "GPU services are not started. Ctrl+C stops both business services."
exec "$PYTHON_BIN" "$BACKEND_DIR/scripts/run-surfaces.py" \
  --host "$SERVICE_HOST" --port "$SERVICE_PORT" --admin-host "$ADMIN_HOST" --admin-port "$ADMIN_PORT"
