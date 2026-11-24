#!/usr/bin/env bash
# Submit 3 repeats x 3 DCU sizes x 2 policies.
set -euo pipefail
root=${1:?remote stageweave root}
for repeat in 1 2 3; do
  for dcus in 1 2 4; do
    cpus=$((8*dcus)); mem=$((20*dcus))
    for strategy in fifo joint; do
      sbatch --export=ALL,SW_DCUS=$dcus,SW_CPUS=$cpus,SW_MEM_MIB=$((1024*mem)),SW_STRATEGY=$strategy,SW_REPEAT=$repeat \
        --cpus-per-task="$cpus" --mem="${mem}G" --gres="dcu:${dcus}" \
        --job-name="sw_${strategy}_${dcus}dcu_r${repeat}" \
        "$root/stageweave_resource/scripts/session_resource.sbatch"
    done
  done
done
