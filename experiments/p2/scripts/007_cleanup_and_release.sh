#!/bin/bash
set -euo pipefail
[[ $(cat "$P2_RUN/results/005r.exit") == 0 && $(cat "$P2_RUN/results/006.exit") == 0 ]]
[[ "$SLURM_JOB_ID" =~ ^[0-9]+$ ]]
[[ -s "$P2_RUN/results/005/e3_correctness.json" ]]
[[ -s "$P2_RUN/runtime_sources/dpgen_run.py" ]]
{
 date --iso-8601=seconds
 hostname
 du -sk "/tmp/sw_p2_$SLURM_JOB_ID" "/tmp/sw_p0_$SLURM_JOB_ID"
 df -h /tmp
} > "$P2_RUN/scratch_before_cleanup.txt"
rm -rf -- "/tmp/sw_p2_$SLURM_JOB_ID" "/tmp/sw_p0_$SLURM_JOB_ID"
{
 date --iso-8601=seconds
 for cleanup_dir in "/tmp/sw_p2_$SLURM_JOB_ID" "/tmp/sw_p0_$SLURM_JOB_ID"; do
  [[ ! -e "$cleanup_dir" ]]
  echo "REMOVED $cleanup_dir"
 done
 df -h /tmp
} > "$P2_RUN/scratch_after_cleanup.txt"
touch "$P2_RUN/STOP"
