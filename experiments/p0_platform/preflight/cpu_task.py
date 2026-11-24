import json
import os
import socket
import sys
import time
from pathlib import Path

record = {
    'task': sys.argv[1], 'host': socket.gethostname(),
    'pid': os.getpid(), 'affinity': sorted(os.sched_getaffinity(0)),
    'start_ns': time.monotonic_ns(),
    'slurm': {k: os.environ.get(k) for k in
              ('SLURM_JOB_ID', 'SLURM_STEP_ID', 'SLURM_CPUS_PER_TASK',
               'SLURM_STEP_GPUS', 'HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES')},
    'cgroup': Path('/proc/self/cgroup').read_text(),
}
deadline = time.monotonic() + 8
value = 1
while time.monotonic() < deadline:
    value = (value * 1664525 + 1013904223) % 2**32
record['end_ns'] = time.monotonic_ns()
Path(sys.argv[2]).write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps(record), flush=True)
