#!/bin/bash
set -euo pipefail
# P4 owns the runtime launcher; use the P4 root exported by the allocation
# script rather than the retired P3 path.
exec /usr/local/python3.12/bin/python3 "$P4_ROOT/scripts/step_runner.py" "$1"
