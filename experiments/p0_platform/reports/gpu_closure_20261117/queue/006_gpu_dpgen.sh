#!/bin/bash
set -euo pipefail
mkdir -p "/tmp/sw_p0_${SLURM_JOB_ID}/site" "/tmp/sw_p0_${SLURM_JOB_ID}/openbabel320" "/tmp/sw_p0_${SLURM_JOB_ID}/sqlite_runtime"
tar -xzf "$SW_ROOT/cpu_runtime_v2.tar.gz" -C "/tmp/sw_p0_${SLURM_JOB_ID}/site"
tar -xzf "$SW_ROOT/openbabel320.tar.gz" -C "/tmp/sw_p0_${SLURM_JOB_ID}/openbabel320"
tar -xzf "$SW_ROOT/sqlite_runtime.tar.gz" -C "/tmp/sw_p0_${SLURM_JOB_ID}/sqlite_runtime"
cp "$SW_ROOT/inside_stage_exec.sh" "$SW_GPU_STAGE/"
source "$SW_ROOT/runtime_env.sh"
export PYTHONPATH="/tmp/sw_p0_${SLURM_JOB_ID}/openbabel320:/tmp/sw_p0_${SLURM_JOB_ID}/sqlite_runtime:$PYTHONPATH"
/usr/local/python3.12/bin/python3 "$SW_ROOT/prepare_gpu_case.py"
cd "$SW_GPU_RUN/case"
timeout 1800 /usr/local/python3.12/bin/python3 "$SW_SITE/bin/dpgen" run param.json machine.json > workflow.stdout 2> workflow.stderr
/usr/local/python3.12/bin/python3 "$SW_ROOT/verify_gpu_closure.py" > gpu_closure_verdict.json
