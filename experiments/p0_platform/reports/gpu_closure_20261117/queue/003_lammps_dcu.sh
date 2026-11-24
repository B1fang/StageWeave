#!/bin/bash
set -euo pipefail
srun --exclusive --exact --mpi=none -n1 -c8 --mem=20G --gres=dcu:1 bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash -c '
 set -euo pipefail
 export LD_LIBRARY_PATH="$SW_GPU_STAGE/prefix/lib:/usr/local/lib/python3.10/dist-packages/torch/lib:$LD_LIBRARY_PATH"
 cp "$SW_ROOT/vendor_job_1145704/frozen_model.pth" model.pth
 cp "$SW_ROOT/minimal_case/iter.000000/01.model_devi/task.000.000000/conf.lmp" .
 plugin=$(find "$SW_GPU_STAGE/prefix" -name "libdeepmd_lmp.so" -print -quit)
 test -f "$plugin"
 cat > input.lammps <<LMP
plugin load $plugin
units metal
boundary p p p
atom_style atomic
read_data conf.lmp
mass 1 28.0855
pair_style deepmd model.pth
pair_coeff * * Si
neighbor 1.0 bin
thermo 1
thermo_style custom step temp pe ke etotal press
velocity all create 50 24680
fix 1 all nvt temp 50 50 0.1
timestep 0.0001
run 10
LMP
 export DP_PROFILER=lammps_dcu_trace
 "$SW_GPU_STAGE/prefix/bin/lmp" -in input.lammps > lammps.log 2>&1
 python3 - <<"PY"
import json
from pathlib import Path
s=Path("lammps.log").read_text()
assert "to gpu 0" in s
p=Path("lammps_dcu_trace_gpu0.json")
d=json.loads(p.read_text()); events=d["traceEvents"]
k=[e for e in events if e.get("cat") in ("kernel","gpu_kernel")]
assert k, sorted(set(e.get("cat","") for e in events))
Path("lammps_dcu_verdict.json").write_text(json.dumps({"passed":True,"gpu_kernel_events":len(k),"kernel_examples":[e["name"] for e in k[:5]]},indent=2))
PY
' > test.log 2>&1
