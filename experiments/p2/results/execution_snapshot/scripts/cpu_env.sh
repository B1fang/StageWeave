#!/bin/bash
set -euo pipefail
p2_cpu_stage=/tmp/sw_p0_${SLURM_JOB_ID}
if [[ ! -f "$p2_cpu_stage/p2_ready" ]]; then
 mkdir -p "$p2_cpu_stage"/{site,openbabel320,sqlite_runtime}
 tar -xzf "$SW_ROOT/cpu_runtime_v2.tar.gz" -C "$p2_cpu_stage/site"
 tar -xzf "$SW_ROOT/openbabel320.tar.gz" -C "$p2_cpu_stage/openbabel320"
 tar -xzf "$SW_ROOT/sqlite_runtime.tar.gz" -C "$p2_cpu_stage/sqlite_runtime"
 touch "$p2_cpu_stage/p2_ready"
fi
source "$SW_ROOT/runtime_env.sh"
export PYTHONPATH="$p2_cpu_stage/openbabel320:$p2_cpu_stage/sqlite_runtime:$PYTHONPATH"
