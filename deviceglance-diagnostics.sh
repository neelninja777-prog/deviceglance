#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PYTHON=$(command -v python3 || true)

if [ -z "$PYTHON" ]; then
  printf '%s\n' "Python 3 was not found. Install Python 3 and try again." >&2
  exit 1
fi

exec "$PYTHON" "$SCRIPT_DIR/Debug.py"
