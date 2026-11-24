#!/bin/bash
set -euo pipefail
exec /usr/local/python3.12/bin/python3 "$P3_ROOT/scripts/step_runner.py" "$1"
