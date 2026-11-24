import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

result = dict(host=socket.gethostname(), affinity=sorted(os.sched_getaffinity(0)),
              job=os.getenv('SLURM_JOB_ID'), step=os.getenv('SLURM_STEP_ID'),
              command=sys.argv[2:], start_ns=time.monotonic_ns(),
              cgroup=Path('/proc/self/cgroup').read_text())
result['exit'] = subprocess.call(sys.argv[2:])
result['end_ns'] = time.monotonic_ns()
Path(sys.argv[1]).write_text(json.dumps(result, indent=2)+'\n')
raise SystemExit(result['exit'])
