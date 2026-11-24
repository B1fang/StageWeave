#!/bin/bash
set -euo pipefail
tar -xzf /public/home/scnethpc26111/p2_extra.tar.gz -C /public/home/scnethpc26111
python3 "$P2_ROOT/scripts/gpu_monitor.py" "$PWD/gpu_timeseries.jsonl" "$PWD/GPU_STOP" & mon=$!
trap 'touch GPU_STOP; wait "$mon"' EXIT
for rep in 1 2 3; do
 mkdir rep_$rep
 ln -s "$P2_ROOT/inputs/data16" "rep_$rep/data16"
 for kind in train train_cpu fp_gpu128; do
  d="$PWD/rep_$rep/$kind";mkdir "$d";cp -r "$P2_ROOT/inputs/$kind/." "$d/"
  gres=dcu:1;[[ "$kind" != train_cpu ]] || gres=none
  (cd "$d"; timeout 600 srun --exclusive --exact --mpi=none -N1 -n1 -c4 --mem=8G --gres="$gres" --cpu-bind=cores bash "$P2_ROOT/scripts/gpu_container_exec.sh" bash "$P2_ROOT/scripts/task_exec.sh" "$kind") || { echo "failed rep$rep $kind $?" >> failures.txt; }
 done
done
