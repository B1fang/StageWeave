#!/bin/bash
set -euo pipefail
printf 'rank=%s local=%s host=%s\n' "${SLURM_PROCID:-}" "${SLURM_LOCALID:-}" "$(hostname)" > "rank_${SLURM_PROCID}.txt"
exec bash /public/home/scnethpc26111/stageweave_p5/scripts/task_exec_p5.sh md
