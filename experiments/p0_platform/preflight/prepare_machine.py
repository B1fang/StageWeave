import json
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
runtime_bin = root.parent / 'runtime_bin'
data = {'api_version': '1.0', 'deepmd_version': '3.1.2'}
for stage, executable in [('train', 'dp'), ('model_devi', 'lmp'), ('fp', 'sw_abacus')]:
    data[stage] = {
        'machine': {'batch_type': 'Shell', 'context_type': 'LocalContext',
                    'local_root': './', 'remote_root': str(root / 'dispatcher' / stage)},
        'resources': {'number_node': 1, 'cpu_per_node': 2, 'gpu_per_node': 0,
                      'group_size': 1, 'para_deg': 1},
        'command': ('srun --exclusive --exact --mpi=none -N1 -n1 -c2 '
                    f'--mem=5G --gres=none --cpu-bind=cores {runtime_bin / executable}'),
    }
(root / 'machine.json').write_text(json.dumps(data, indent=2)+'\n')
