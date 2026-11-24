#!/bin/bash
set -euo pipefail
source "$SW_ROOT/runtime_env.sh"
export PYTHONPATH="/tmp/sw_p0_${SLURM_JOB_ID}/openbabel320:$PYTHONPATH"
case_dir="$SW_ROOT/minimal_case"
python3 "$SW_ROOT/prepare_machine.py" "$case_dir"
cd "$case_dir"
timeout 500 /usr/local/python3.12/bin/python3 "$SW_SITE/bin/dpgen" run param.json machine.json > workflow.stdout 2> workflow.stderr
python3 - <<'PY' > workflow_verdict.json
import json
from pathlib import Path
import numpy as np
import dpdata
records=[tuple(map(int,line.split())) for line in Path('record.dpgen').read_text().splitlines()]
assert all((0,i) in records for i in range(9)), records
fp=list(Path('iter.000000/02.fp').glob('data.*'))
assert fp, 'No new FP data'
counts=[len(dpdata.LabeledSystem(str(d),fmt='deepmd/npy')) for d in fp]
assert sum(counts)>=1
models=list(Path('iter.000000/00.train').glob('graph.*.pb'))
assert len(models)==2, models
devi=list(Path('iter.000000/01.model_devi').glob('task.*/model_devi.out'))
assert devi
assert all(np.isfinite(np.loadtxt(d)).all() for d in devi)
assert (1,2) in records, 'New FP labels have not reached the next training round'
input1=json.loads(Path('iter.000001/00.train/000/input.json').read_text())
systems=input1['training']['training_data']['systems']
assert any('data.000' in s or 'data.iters' in s for s in systems), systems
print(json.dumps(dict(passed=True,completed_stages=records,new_fp_frames=counts,
                     models=[str(p) for p in models],next_training_systems=systems),indent=2))
PY
