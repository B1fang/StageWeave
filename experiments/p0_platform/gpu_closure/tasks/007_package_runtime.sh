#!/bin/bash
set -euo pipefail
srun --exact --mpi=none -n1 -c2 --mem=4G --gres=none bash -c '
 set -euo pipefail
 mkdir -p "$SW_GPU_STAGE/export"
 cp "$SW_GPU_STAGE/abacus_build/abacus_pw_serial" "$SW_GPU_STAGE/export/"
 cp "$SW_GPU_STAGE/libhip_launch_counter.so" "$SW_GPU_STAGE/export/"
 cp "$SW_GPU_STAGE/gpu_container_exec.sh" "$SW_GPU_STAGE/export/"
 cp "$SW_GPU_STAGE/vendor_env.sh" "$SW_GPU_STAGE/export/"
 cp "$SW_GPU_STAGE/inside_stage_exec.sh" "$SW_GPU_STAGE/export/"
 cp "$SW_GPU_STAGE/abacus_build/CMakeCache.txt" "$SW_GPU_STAGE/export/abacus_CMakeCache.txt"
 cp "$SW_GPU_STAGE/deepmd_build/CMakeCache.txt" "$SW_GPU_STAGE/export/deepmd_CMakeCache.txt"
 cp "$SW_GPU_STAGE/lammps_build/CMakeCache.txt" "$SW_GPU_STAGE/export/lammps_CMakeCache.txt"
 tar -czf "$SW_GPU_RUN/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE" prefix math export
 sha256sum "$SW_GPU_RUN/gpu_native_runtime.tar.gz" > "$SW_GPU_RUN/gpu_native_runtime.tar.gz.sha256"
'
