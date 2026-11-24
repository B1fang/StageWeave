import ctypes
import json
import os

lib = ctypes.CDLL('libamdhip64.so')
count = ctypes.c_int(-1)
code = lib.hipGetDeviceCount(ctypes.byref(count))
print(json.dumps(dict(job=os.getenv('SLURM_JOB_ID'), step=os.getenv('SLURM_STEP_ID'),
                     affinity=sorted(os.sched_getaffinity(0)),
                     hip_status=code, visible_dcu=count.value,
                     hip_env=os.getenv('HIP_VISIBLE_DEVICES'),
                     rocr_env=os.getenv('ROCR_VISIBLE_DEVICES')), indent=2))
