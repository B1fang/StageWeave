#!/bin/bash
set -euo pipefail
python3 - <<'CHECK'
import json,os
from pathlib import Path
r=Path(os.environ['P2_RUN'])/'results/004c'
a,b=[json.loads((r/f'probe_{i}.json').read_text()) for i in range(2)]
assert all(x['device_count']==1 and x['result']==32 for x in [a,b])
assert a['uuid']!=b['uuid'] and a['uuid']!='None' and b['uuid']!='None'
assert a['host_step_gpus']!=b['host_step_gpus']
assert not(set(a['affinity'])&set(b['affinity']))
ids=[json.loads(x['smi_identity'])['card0'] for x in [a,b]]
assert ids[0]['Unique ID']!=ids[1]['Unique ID'] and ids[0]['PCI Bus']!=ids[1]['PCI Bus']
Path('two_dcu_probe_verdict.json').write_text(json.dumps({'passed':True,'physical_identity':ids,'uuids':[a['uuid'],b['uuid']],'disjoint_cpu':True,'correction':'004c incorrectly compared container-local logical device indices; original failure retained'},indent=2))
CHECK
