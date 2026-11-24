#!/bin/bash
set -euo pipefail
srun --exact --mpi=none -n1 -c2 --mem=4G --gres=none bash -c '
  mkdir -p "/tmp/sw_p0_${SLURM_JOB_ID}/site"
  tar -xzf "$SW_ROOT/cpu_runtime_v2.tar.gz" -C "/tmp/sw_p0_${SLURM_JOB_ID}/site"
  echo "Runtime unpacked on $(hostname) in /tmp/sw_p0_${SLURM_JOB_ID}/site"
'
