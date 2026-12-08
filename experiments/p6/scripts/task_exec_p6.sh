#!/bin/bash
# Executed inside the vendor container for DCU Tasks (Train, MD).
# DP-GEN appends its own arguments (``train input.json``, ``freeze``,
# ``-i input.lammps -v restart N``); they are intentionally ignored so the
# native and StageWeave paths run byte-identical payloads.
set -euo pipefail
export LD_LIBRARY_PATH="$SW_GPU_STAGE/prefix/lib:/usr/local/lib/python3.10/dist-packages/torch/lib:$SW_GPU_STAGE/math/usr/lib/x86_64-linux-gnu:/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
mode=${1:?mode}; shift || true
case "$mode" in
  train|train_native)
    # Train + freeze in the first call; the later ``freeze`` call is a no-op.
    if [[ ! -s frozen_model.pth ]]; then
      if [[ ! -f model.ckpt.pt ]]; then python3 -m deepmd --pt train input.json
      else python3 -m deepmd --pt train input.json --restart model.ckpt; fi
      latest=$(ls -1t model.ckpt-*.pt | head -1)
      if [[ "$(readlink -f "$latest")" != "$(readlink -f model.ckpt.pt 2>/dev/null || true)" ]]; then cp "$latest" model.ckpt.pt; fi
      python3 -m deepmd --pt freeze -c model.ckpt.pt -o frozen_model.pth
    fi
    ;;
  md)
    export LAMMPS_PLUGIN_PATH="$SW_GPU_STAGE/prefix/lib/deepmd_lmp"
    exec "$SW_GPU_STAGE/prefix/bin/lmp" -v restart 0 -in input.lammps
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2;;
esac
