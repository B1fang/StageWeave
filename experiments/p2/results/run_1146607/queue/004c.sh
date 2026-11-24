#!/bin/bash
set -euo pipefail
[[ $(cat "$P2_RUN/results/004b.exit") == 0 ]]
for i in 0 1; do
 srun --exclusive --exact --mpi=none -N1 -n1 -c4 --mem=8G --gres=dcu:1 --cpu-bind=cores bash "$P2_ROOT/scripts/dcu_probe_step.sh" "$PWD/probe_$i" > "probe_$i.json" 2> "probe_$i.err" &
 pids[$i]=$!
done
for i in 0 1; do wait "${pids[$i]}"; done
python3 - <<'PY2'
import json
from pathlib import Path
a,b=[json.loads(Path(f'probe_{i}.json').read_text()) for i in range(2)]
assert a['env']['ROCR_VISIBLE_DEVICES']!=b['env']['ROCR_VISIBLE_DEVICES'],(a,b)
assert not(set(a['affinity'])&set(b['affinity'])),(a,b)
Path('two_dcu_probe_verdict.json').write_text(json.dumps({'passed':True,'isolated_masks':[a['env'],b['env']],'disjoint_cpu':True},indent=2))
PY2
