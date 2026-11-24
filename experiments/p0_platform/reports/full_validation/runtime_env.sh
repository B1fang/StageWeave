#!/bin/bash
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export SW_SITE="$SW_ROOT/cpu_runtime"
if [[ -n "${SLURM_JOB_ID:-}" && -d "/tmp/sw_p0_${SLURM_JOB_ID}/site" ]]; then
  export SW_SITE="/tmp/sw_p0_${SLURM_JOB_ID}/site"
fi
export PYTHONPATH="$SW_SITE"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export PATH="$SW_ROOT/runtime_bin:$PATH"
export LD_LIBRARY_PATH="$SW_SITE/lib:$SW_SITE/nvidia/cuda_runtime/lib:${LD_LIBRARY_PATH:-}"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export DP_INTRA_OP_PARALLELISM_THREADS=1 DP_INTER_OP_PARALLELISM_THREADS=1
export TF_NUM_INTRAOP_THREADS=1 TF_NUM_INTEROP_THREADS=1 TF_CPP_MIN_LOG_LEVEL=2
export CUDA_VISIBLE_DEVICES=-1
if [[ -f "$SW_ROOT/runtime_lib/libsqlite3.so.0" ]]; then
  case ":${LD_PRELOAD:-}:" in
    *":$SW_ROOT/runtime_lib/libsqlite3.so.0:"*) ;;
    *) export LD_PRELOAD="$SW_ROOT/runtime_lib/libsqlite3.so.0${LD_PRELOAD:+:$LD_PRELOAD}" ;;
  esac
fi
