#!/bin/bash
set -euo pipefail
prefix=$1
scontrol -dd show step "${SLURM_JOB_ID}.${SLURM_STEP_ID}" > "$prefix.step.txt"
exec bash "$P2_ROOT/scripts/gpu_container_exec.sh" python3 "$P2_ROOT/scripts/dcu_two_step_probe.py" "${SLURM_STEP_GPUS:-unset}"
