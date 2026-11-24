#!/bin/bash
set -euo pipefail
source "$SW_ROOT/runtime_env.sh"
cp "$SW_ROOT/minimal_case/standalone_train.json" input.json
srun --exclusive --exact --mpi=none -n1 -c2 --mem=5G --gres=none --cpu-bind=cores python3 "$SW_ROOT/timed_exec.py" "$PWD/cpu_train.json" dp --tf train input.json > cpu_train.log 2>&1 &
cpu=$!
env -u CUDA_VISIBLE_DEVICES srun --exclusive --exact --mpi=pmix -n1 -c2 --mem=3G --gres=dcu:1 --cpu-bind=cores python3 "$SW_ROOT/timed_exec.py" "$PWD/dcu_lammps.json" /public/home/scnethpc26111/lammps-bw-20261015/build/lmp -sf gpu -pk gpu 1 -in "$SW_ROOT/colocated_gpu.in" -log gpu_lammps.log > dcu_lammps.log 2>&1 &
gpu=$!
rc=0; rg=0
wait "$cpu" || rc=$?
wait "$gpu" || rg=$?
printf 'cpu=%s gpu=%s\n' "$rc" "$rg"
python3 - <<'PY' > colocation_verdict.json
import json
from pathlib import Path
a,b=[json.loads(Path(p+'.json').read_text()) for p in ('cpu_train','dcu_lammps')]
overlap=(min(a['end_ns'],b['end_ns'])-max(a['start_ns'],b['start_ns']))/1e9
ok=(a['exit']==b['exit']==0 and a['job']==b['job'] and a['host']==b['host']
    and set(a['affinity']).isdisjoint(b['affinity']) and overlap>0)
print(json.dumps(dict(passed=ok,overlap_seconds=overlap,cpu=a['affinity'],dcu_cpu=b['affinity']),indent=2))
assert ok
PY
srun --exclusive --exact --mpi=none -n1 -c2 --mem=5G --gres=none --cpu-bind=cores dp --tf freeze -o frozen_model.pb > freeze.log 2>&1
srun --exclusive --exact --mpi=none -n1 -c2 --mem=5G --gres=none --cpu-bind=cores dp --tf test -m frozen_model.pb -s "$SW_ROOT/minimal_case/initial" -n 2 > inference.log 2>&1
