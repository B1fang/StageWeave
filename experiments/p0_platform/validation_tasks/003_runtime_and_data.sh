#!/bin/bash
set -euo pipefail
source "$SW_ROOT/runtime_env.sh"
python3 "$SW_ROOT/prepare_case.py" "$SW_ROOT/minimal_case"
srun --mpi=none --exact -n1 -c2 --mem=5G --gres=none --cpu-bind=cores python3 - <<'PY'
import json, os
from pathlib import Path
from importlib.metadata import version
import numpy as np
import tensorflow as tf
import dpdata
root=Path(os.environ['SW_ROOT'])/'minimal_case'
for p in ('dpgen','dpdispatcher','deepmd-kit','tensorflow-cpu','torch','lammps'):
    print(p,version(p),flush=True)
print('TF accelerators:',tf.config.list_physical_devices('GPU'),flush=True)
data=None
for i in range(2):
    system=dpdata.LabeledSystem(str(root/f'seed_{i}'),fmt='abacus/scf')
    assert len(system)==1 and system.get_natoms()==2
    assert np.isfinite(system['energies']).all() and np.isfinite(system['forces']).all()
    print('Real seed',i,'energy',system['energies'],'forces',system['forces'],flush=True)
    if data is None: data=system
    else: data.append(system)
data.to_deepmd_npy(str(root/'initial'),set_size=2)
params=json.loads((root/'training_template.json').read_text())
params['training']['training_data']['systems']=[str(root/'initial')]
(root/'standalone_train.json').write_text(json.dumps(params,indent=2))
print('Wrote',len(data),'real FP frames',flush=True)
PY
srun --mpi=none --exact -n1 -c2 --mem=5G --gres=none --cpu-bind=cores lmp -h > lmp_runtime_help.txt 2>&1
