#!/bin/bash
set -euo pipefail
export LD_LIBRARY_PATH="$SW_GPU_STAGE/prefix/lib:/usr/local/lib/python3.10/dist-packages/torch/lib:$SW_GPU_STAGE/math/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
mode=${1:?mode}; shift || true
case "$mode" in
  train)
    # DP-GEN's native train command performs the checkpoint-to-frozen-model
    # transition in the same task.  Keep that contract when the task is
    # detached from DPDispatcher.
    # DPDispatcher may append its native freeze command to the captured
    # command, so this wrapper is intentionally idempotent.
    if [[ ! -s frozen_model.pth ]]; then
      if [[ ! -f model.ckpt.pt ]]; then
        python3 -m deepmd --pt train input.json
      else
        python3 -m deepmd --pt train input.json --restart model.ckpt
      fi
      latest=$(ls -1t model.ckpt-*.pt | head -1)
      if [[ "$(readlink -f "$latest")" != "$(readlink -f model.ckpt.pt 2>/dev/null || true)" ]]; then
        cp "$latest" model.ckpt.pt
      fi
      python3 -m deepmd --pt freeze -c model.ckpt.pt -o frozen_model.pth
    fi
    ;;
  md)
    export LAMMPS_PLUGIN_PATH="$SW_GPU_STAGE/prefix/lib/deepmd_lmp"
    export SW_HIP_COUNTER_FILE="$PWD/hip_launches.json"
    export LD_PRELOAD="$SW_GPU_STAGE/libhip_launch_counter.so"
    exec "$SW_GPU_STAGE/prefix/bin/lmp" -v restart 0 -in input.lammps
    ;;
  fp_cpu)
    # DP-GEN's generic ABACUS template carries device=gpu.  A CPU FP task
    # must select the validated CPU backend explicitly; this edits only the
    # staged execution copy, and the same wrapper is used by native and
    # StageWeave references.
    if [[ -f INPUT ]]; then
      sed -i -E 's/^[[:space:]]*device[[:space:]]+(gpu|GPU)[[:space:]]*$/device cpu/' INPUT
    fi
    # Reuse the exact P2 CPU-FP process wrapper.  Besides collecting the
    # process record, it preserves the validated host-to-container execution
    # path used by the successful CPU ABACUS calibration.
    exec python3 /public/home/scnethpc26111/stageweave_p2/scripts/monitor_run.py \
      fp_cpu "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2;;
esac
