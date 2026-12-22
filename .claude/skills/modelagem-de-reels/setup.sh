#!/usr/bin/env sh
set -eu
SKILL_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$SKILL_DIR/scripts/setup.py" "$@"
