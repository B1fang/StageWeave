#!/bin/bash
set -euo pipefail
srun --exclusive --exact --mpi=none -n1 -c8 --mem=20G --gres=dcu:1 bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash -c '
 set -euo pipefail
 export LD_LIBRARY_PATH="$SW_GPU_STAGE/math/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH"
 g++ -shared -fPIC -std=c++17 -D__HIP_PLATFORM_AMD__ -I/opt/dtk/hip/include "$SW_ROOT/hip_launch_counter.cpp" -ldl -o "$SW_GPU_STAGE/libhip_launch_counter.so"
 cp "$SW_ROOT/minimal_case/seed_0/INPUT" .
 cp "$SW_ROOT/minimal_case/seed_0/STRU" .
 cp "$SW_ROOT/minimal_case/seed_0/KPT" .
 cp "$SW_ROOT/minimal_case/pseudo/Si.upf" .
 sed -i "s|pseudo_dir.*|pseudo_dir .|" INPUT
 sed -i "s/^device .*/device gpu/;s/^suffix .*/suffix ABACUS/" INPUT
 export SW_HIP_COUNTER_FILE="$PWD/hip_launches.json"
 LD_PRELOAD="$SW_GPU_STAGE/libhip_launch_counter.so" "$SW_GPU_STAGE/abacus_build/abacus_pw_serial" > abacus.log 2>&1
 python3 - <<"PY"
import json
from pathlib import Path
import re
s=Path("OUT.ABACUS/running_scf.log").read_text()
assert any(x in s.lower() for x in ("convergence has been achieved","convergence is achieved"))
v=json.loads(Path("hip_launches.json").read_text())
assert sum(v.values())>0,v
print(json.dumps({"passed":True,"hip_launches":v}))
Path("abacus_dcu_verdict.json").write_text(json.dumps({"passed":True,"hip_launches":v},indent=2))
PY
' > test.log 2>&1
