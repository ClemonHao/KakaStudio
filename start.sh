#!/bin/sh
# Foreground creative workspace: serves the bundled frontend and business API.
# Select creative/admin/GPU surfaces; GPU is opt-in and no local Agent is spawned.
set -eu
ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BACKEND_DIR="$ROOT_DIR/backend"
SERVICE_HOST=${KAKA_WEB_HOST:-0.0.0.0}
SERVICE_PORT=${KAKA_WEB_PORT:-4173}
ADMIN_HOST=${KAKA_ADMIN_HOST:-127.0.0.1}
ADMIN_PORT=${KAKA_ADMIN_PORT:-4174}
GPU_HOST=${KAKA_GPU_HOST:-127.0.0.1}
SERVICES=${KAKA_SERVICES:-4173,4174}
INSTALL=0
CHECK=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --install) INSTALL=1 ;;
    --check) CHECK=1 ;;
    --host|--port|--admin-host|--admin-port|--gpu-host|--services)
      OPTION=$1
      shift
      if [ "$#" -eq 0 ]; then echo "Missing value for $OPTION" >&2; exit 2; fi
      case "$OPTION" in
        --host) SERVICE_HOST=$1 ;; --port) SERVICE_PORT=$1 ;;
        --admin-host) ADMIN_HOST=$1 ;; --admin-port) ADMIN_PORT=$1 ;;
        --gpu-host) GPU_HOST=$1 ;; --services) SERVICES=$1 ;;
      esac ;;
    -h|--help)
      echo "Usage: bash start.sh [--services 4173,4174,4175] [--install] [--check] [--host ADDRESS] [--port PORT] [--admin-host ADDRESS] [--admin-port PORT] [--gpu-host ADDRESS]"
      echo "--install: create backend/.venv if missing and install locked dependencies"
      echo "--check: validate environment, assets and port without creating accounts or starting services"
      echo "--services: comma-separated services to enable; default 4173,4174 (or KAKA_SERVICES)."
      echo "Examples: --services 4173 | --services 4174,4175 | --services 4173,4174,4175"
      echo "Default: creative 0.0.0.0:4173 + admin 127.0.0.1:4174. GPU is opt-in at 127.0.0.1:4175."
      echo "Ctrl+C stops selected services. No local Agent is started."
      exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
WEB_ENABLED=0
ADMIN_ENABLED=0
GPU_ENABLED=0
case "$SERVICES" in ''|,*|*,|*,,*) echo "Invalid --services: choose a non-empty combination of 4173,4174,4175" >&2; exit 2 ;; esac
PREVIOUS_IFS=$IFS
IFS=,
for SERVICE in $SERVICES; do
  case "$SERVICE" in
    4173) if [ "$WEB_ENABLED" -eq 1 ]; then echo "Duplicate service: 4173" >&2; exit 2; fi; WEB_ENABLED=1 ;;
    4174) if [ "$ADMIN_ENABLED" -eq 1 ]; then echo "Duplicate service: 4174" >&2; exit 2; fi; ADMIN_ENABLED=1 ;;
    4175) if [ "$GPU_ENABLED" -eq 1 ]; then echo "Duplicate service: 4175" >&2; exit 2; fi; GPU_ENABLED=1 ;;
    *) echo "Invalid service: $SERVICE (choose 4173,4174,4175)" >&2; exit 2 ;;
  esac
done
IFS=$PREVIOUS_IFS
set --
if [ "$WEB_ENABLED" -eq 1 ]; then set -- "$@" "$SERVICE_PORT"; fi
if [ "$ADMIN_ENABLED" -eq 1 ]; then set -- "$@" "$ADMIN_PORT"; fi
if [ "$GPU_ENABLED" -eq 1 ]; then set -- "$@" 4175; fi
CHECKED_PORTS=""
for VALUE in "$@"; do
  case "$VALUE" in ''|*[!0-9]*) echo "Invalid port: $VALUE" >&2; exit 2 ;; esac
  if [ "$VALUE" -lt 1 ] || [ "$VALUE" -gt 65535 ]; then
    echo "Port must be between 1 and 65535" >&2; exit 2
  fi
  for CHECKED_PORT in $CHECKED_PORTS; do
    if [ "$VALUE" -eq "$CHECKED_PORT" ]; then echo "Selected services must use different ports" >&2; exit 2; fi
  done
  CHECKED_PORTS="$CHECKED_PORTS $VALUE"
done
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
  --services "$SERVICES" --host "$SERVICE_HOST" --port "$SERVICE_PORT" --admin-host "$ADMIN_HOST" --admin-port "$ADMIN_PORT" --gpu-host "$GPU_HOST"
if [ "$CHECK" -eq 1 ]; then
  echo "PASS: selected services ($SERVICES) are ready; no services started."
  exit 0
fi
cd "$BACKEND_DIR"
umask 077
# Force the business surface even if the caller previously exported KAKA_SURFACE=gpu.
export KAKA_SURFACE=user
export KAKA_SECURE_COOKIE=${KAKA_SECURE_COOKIE:-0}
"$PYTHON_BIN" -m backend.init_admin
if [ "$WEB_ENABLED" -eq 1 ]; then echo "Creative workspace + business API: $SERVICE_HOST:$SERVICE_PORT"; fi
echo "Admin credentials if newly created: backend/.local/bootstrap-admin.txt"
if [ "$ADMIN_ENABLED" -eq 1 ]; then echo "Account administration: $ADMIN_HOST:$ADMIN_PORT"; fi
if [ "$GPU_ENABLED" -eq 1 ]; then echo "GPU console + hub: $GPU_HOST:4175"; else echo "GPU services are not started."; fi
echo "Ctrl+C stops all selected services. No local Agent is started."
exec "$PYTHON_BIN" "$BACKEND_DIR/scripts/run-surfaces.py" \
  --services "$SERVICES" --host "$SERVICE_HOST" --port "$SERVICE_PORT" --admin-host "$ADMIN_HOST" --admin-port "$ADMIN_PORT" --gpu-host "$GPU_HOST"
