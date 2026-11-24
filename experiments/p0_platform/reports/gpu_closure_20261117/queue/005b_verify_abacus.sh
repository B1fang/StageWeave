#!/bin/bash
set -euo pipefail
python3 - <<'PY'
import os,json,math,re
from pathlib import Path
p=Path(os.environ['SW_GPU_RUN'])/'results/005_abacus_dcu'
s=(p/'OUT.ABACUS/running_scf.log').read_text()
assert 'charge density convergence is achieved' in s
assert 'RUNNING WITH DEVICE  : GPU / BW' in s
energy=float(re.search(r'!FINAL_ETOT_IS\s+([\d.eE+-]+)',s)[1]);assert math.isfinite(energy)
lines=[l.split() for l in (p/'abacus.log').read_text().splitlines() if re.match(r'^\s*CG\d+\s',l)]
residual=float(lines[-1][-2]);assert residual<1e-6, residual
counter=json.loads((p/'hip_launches.json').read_text());assert sum(counter.values())>0
print(json.dumps(dict(passed=True,scf_residual=residual,energy_eV=energy,device='GPU / BW',hip_launches=counter),indent=2))
Path('abacus_dcu_verdict.json').write_text(json.dumps(dict(passed=True,scf_residual=residual,energy_eV=energy,device='GPU / BW',hip_launches=counter),indent=2))
PY
