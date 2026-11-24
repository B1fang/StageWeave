#!/bin/bash
set -euo pipefail
python3 "$P2_ROOT/scripts/gpu_monitor.py" "$PWD/gpu_timeseries.jsonl" "$PWD/GPU_STOP" & mon=$!
trap 'touch GPU_STOP; wait "$mon"' EXIT
python3 "$P2_ROOT/scripts/e2_driver.py"
