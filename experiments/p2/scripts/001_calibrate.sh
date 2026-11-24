#!/bin/bash
set -euo pipefail
/opt/hyhal/bin/hy-smi --showuse --showmemuse --showmeminfo vram --json > smi_probe.json 2> smi_probe.err || true
/opt/hyhal/bin/hy-smi --help > smi_help.txt
python3 "$P2_ROOT/scripts/gpu_monitor.py" "$PWD/gpu_timeseries.jsonl" "$PWD/GPU_STOP" & mon=$!
trap 'touch GPU_STOP; wait "$mon"' EXIT
for kind in train md fp_cpu fp_gpu; do
 mkdir "$kind";cp -r "$P2_ROOT/inputs/$kind/." "$kind/"
 if [[ "$kind" == train ]]; then ln -s "$P2_ROOT/inputs/data16" data16; fi
 gres=dcu:1;[[ "$kind" != fp_cpu ]] || gres=none
 (cd "$kind"; timeout 600 srun --exclusive --exact --mpi=none -N1 -n1 -c4 --mem=8G --gres="$gres" --cpu-bind=cores bash "$P2_ROOT/scripts/gpu_container_exec.sh" bash "$P2_ROOT/scripts/task_exec.sh" "$kind") || { echo "failed $kind $?" >> failures.txt; }
done
