#!/bin/sh
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$PROJECT_DIR"
export KAKA_SURFACE=gpu
export KAKA_GPU_MODULE_ROOT="$PROJECT_DIR/gpu-manager"
export KAKA_GPU_CONFIG="$PROJECT_DIR/config/local.yaml"
export KAKA_GPU_STATE_DIR="$PROJECT_DIR/.runtime/hub"
export PYTHONPATH="$PROJECT_DIR/gpu-manager:$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
exec "$PROJECT_DIR/.venv/bin/python" -m uvicorn backend.main:app --host 0.0.0.0 --port 4175 --no-access-log --workers 1 --ws-max-size 262144 --ws-ping-interval 30 --ws-ping-timeout 30
