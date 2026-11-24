#!/bin/bash
set -euo pipefail
base=$PWD
python3 "$P2_ROOT/scripts/gpu_monitor.py" "$PWD/gpu_timeseries.jsonl" "$PWD/GPU_STOP" & mon=$!
trap 'touch "$base/GPU_STOP"; wait "$mon"' EXIT
mkdir -p rep_1/train_cpu
ln -s "$P2_ROOT/inputs/data16" rep_1/data16
cp -r "$P2_ROOT/inputs/train_cpu/." rep_1/train_cpu/
cd rep_1/train_cpu
srun --exclusive --exact --mpi=none -N1 -n1 -c4 --mem=8G --gres=none --cpu-bind=cores bash "$P2_ROOT/scripts/gpu_container_exec.sh" bash "$P2_ROOT/scripts/task_exec.sh" train_cpu
