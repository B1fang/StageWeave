#!/bin/bash
set -euo pipefail
# Repeat independent runs after the calibration; exact input copies and quotas.
python3 "$P2_ROOT/scripts/gpu_monitor.py" "$PWD/gpu_timeseries.jsonl" "$PWD/GPU_STOP" & mon=$!
trap 'touch GPU_STOP; wait "$mon"' EXIT
printf 'perf_event_paranoid=' > telemetry_capabilities.txt
cat /proc/sys/kernel/perf_event_paranoid >> telemetry_capabilities.txt
for c in perf likwid-perfctr rocprof rocprofv2; do command -v "$c" >> telemetry_capabilities.txt 2>&1 || true; done
for rep in 1 2 3; do
 mkdir rep_$rep
 ln -s "$P2_ROOT/inputs/data16" "rep_$rep/data16"
 for kind in train md fp_cpu fp_gpu; do
  d="$PWD/rep_$rep/$kind";mkdir "$d";cp -r "$P2_ROOT/inputs/$kind/." "$d/"
  gres=dcu:1;[[ "$kind" != fp_cpu ]] || gres=none
  (cd "$d"; timeout 600 srun --exclusive --exact --mpi=none -N1 -n1 -c4 --mem=8G --gres="$gres" --cpu-bind=cores bash "$P2_ROOT/scripts/gpu_container_exec.sh" bash "$P2_ROOT/scripts/task_exec.sh" "$kind") || { echo "failed rep$rep $kind $?" >> failures.txt; }
 done
done
