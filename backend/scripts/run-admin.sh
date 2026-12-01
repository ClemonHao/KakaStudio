#!/bin/sh
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export KAKA_SURFACE=admin
export PORT=4174
exec "$PROJECT_DIR/scripts/run-backend.sh"
