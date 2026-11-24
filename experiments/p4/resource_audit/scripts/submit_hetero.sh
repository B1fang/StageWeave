#!/usr/bin/env bash
# CPU-ABACUS FP versus GPU/DCU Train/MD, fixed 2-DCU allocation.
set -euo pipefail
root=${1:?remote stageweave root}
for repeat in 1 2 3; do
  for strategy in fifo joint; do
    sbatch --export=ALL,SW_DCUS=2,SW_CPUS=16,SW_MEM_MIB=40960,SW_FP_DCU=0,SW_STRATEGY=$strategy,SW_REPEAT=$repeat \
      --cpus-per-task=16 --mem=40G --gres=dcu:2 \
      --job-name="sw_hetero_${strategy}_r${repeat}" \
      "$root/stageweave_resource/scripts/session_resource.sbatch"
  done
done
