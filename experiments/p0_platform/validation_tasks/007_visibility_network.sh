#!/bin/bash
set -euo pipefail
source "$SW_ROOT/runtime_env.sh"
env -u CUDA_VISIBLE_DEVICES srun --exclusive --exact --mpi=none -n1 -c2 --mem=2G --gres=none --cpu-bind=cores python3 "$SW_ROOT/device_visibility.py" > cpu_visibility.json
env -u CUDA_VISIBLE_DEVICES srun --exclusive --exact --mpi=none -n1 -c2 --mem=2G --gres=dcu:1 --cpu-bind=cores python3 "$SW_ROOT/device_visibility.py" > dcu_visibility.json
python3 - <<'PY' > visibility_verdict.json
import json
from pathlib import Path
a=json.loads(Path('cpu_visibility.json').read_text())
b=json.loads(Path('dcu_visibility.json').read_text())
ok=a['visible_dcu']==0 and b['visible_dcu']==1 and b['hip_status']==0
print(json.dumps(dict(passed=ok,cpu_step_dcu=a['visible_dcu'],dcu_step_dcu=b['visible_dcu']),indent=2))
PY
set +e
srun --exclusive --exact --mpi=none -n1 -c1 --mem=1G --gres=none timeout 8 curl -I --connect-timeout 4 --max-time 6 https://pypi.org/simple/deepmd-kit/ > compute_network.txt 2>&1
echo "network_probe_exit=$?" >> compute_network.txt
