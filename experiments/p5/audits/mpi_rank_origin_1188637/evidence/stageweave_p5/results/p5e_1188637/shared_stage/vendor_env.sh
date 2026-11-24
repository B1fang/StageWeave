#!/bin/bash
# Runtime paths from the public Hygon image config, used only inside that image.
export PATH=/opt/ucx/bin:/opt/dtk/bin:/opt/dtk/llvm/bin:/opt/dtk/hip/bin:/opt/dtk/hip/bin/hipify:/opt/hyhal/bin:/opt/dtk/opencl/bin:/opt/mpi/bin:/opt/hwloc/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export LD_LIBRARY_PATH=/opt/ucx/lib:/opt/dtk/dcc/gcvm/lib:/opt/dtk/hip/lib:/opt/dtk/llvm/lib:/opt/dtk/lib:/opt/dtk/lib64:/opt/hyhal/lib:/opt/hyhal/lib64:/opt/dtk/dushmem/lib:/opt/dtk/opencl/lib:/opt/mpi/lib:/opt/hwloc/lib
export ROCM_PATH=/opt/dtk HIP_PATH=/opt/dtk/hip HYHAL_PATH=/opt/hyhal
# Docker deployment expects /opt/hyhal to be populated by the host. The image
# also carries a matching user-space copy, which we select explicitly.
export LD_LIBRARY_PATH="/opt/dtk/.hyhal/lib:/opt/dtk/.hyhal/lib64:/opt/dtk/.hyhal/rocm_smi/lib:/opt/dtk/.hyhal/hydm/lib:/opt/dtk/.hyhal/NanoLog/lib:$LD_LIBRARY_PATH"
export HYDMI_LIB=/opt/dtk/.hyhal/hydm/lib/libhydmi.so
# Prefer the read-only mounted host driver userspace when present.
export LD_LIBRARY_PATH="/opt/hyhal/lib:/opt/hyhal/lib64:/opt/hyhal/rocm_smi/lib:/opt/hyhal/hydm/lib:$LD_LIBRARY_PATH"
if [[ -f /opt/hyhal/lib/libhydmi.so ]]; then
  export HYDMI_LIB=/opt/hyhal/lib/libhydmi.so
elif [[ -f /opt/hyhal/hydm/lib/libhydmi.so ]]; then
  export HYDMI_LIB=/opt/hyhal/hydm/lib/libhydmi.so
fi
export PYTHONPATH="$SW_VENDOR_PY"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUM_WORKERS=0
export DP_INTRA_OP_PARALLELISM_THREADS=1 DP_INTER_OP_PARALLELISM_THREADS=1
export XDG_CACHE_HOME="${SW_VENDOR_PY%/python}/cache"
export TORCH_HOME="$XDG_CACHE_HOME/torch"
