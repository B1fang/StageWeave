#!/bin/bash
set -euo pipefail
srun --exclusive --exact --mpi=none -n1 -c8 --mem=20G --gres=dcu:1 bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash -c '
 set -euo pipefail
 # DTK 26.04 rocPRIM requires C++14; ABACUS 3.9 defaults to C++11.
 python3 - <<"PYFIX"
from pathlib import Path
p=Path(__import__("os").environ["SW_GPU_STAGE"])/"abacus-develop-3.9.0/CMakeLists.txt"
s=p.read_text()
assert "set(CMAKE_CXX_STANDARD 11)" in s
p.write_text(s.replace("set(CMAKE_CXX_STANDARD 11)","set(CMAKE_CXX_STANDARD 14)",1))
PYFIX
 diff -u <(tar -xOzf "$SW_ROOT/abacus-v3.9.0.tar.gz" abacus-develop-3.9.0/CMakeLists.txt) "$SW_GPU_STAGE/abacus-develop-3.9.0/CMakeLists.txt" > abacus_cxx14.patch || [[ $? == 1 ]]
 mkdir -p "$SW_GPU_STAGE/math"
 tar -xzf "$SW_ROOT/jammy_math.tar.gz" -C "$SW_GPU_STAGE/math"
 export LD_LIBRARY_PATH="$SW_GPU_STAGE/math/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH"
 export HIPCC_COMPILE_FLAGS_APPEND="--offload-arch=gfx936 -std=c++14"
 export HCC_AMDGPU_TARGET=gfx936
 cmake -S "$SW_GPU_STAGE/abacus-develop-3.9.0" -B "$SW_GPU_STAGE/abacus_build" -G Ninja \
   -D CMAKE_BUILD_TYPE=Release -D CMAKE_CXX_COMPILER=/opt/dtk/llvm/bin/clang++ \
   -D ENABLE_LCAO=OFF -D ENABLE_MPI=OFF -D USE_OPENMP=OFF -D USE_ELPA=OFF \
   -D USE_ROCM=ON -D ROCM_PATH=/opt/dtk -D HIP_PATH=/opt/dtk/hip \
   -D CMAKE_PREFIX_PATH="/opt/dtk;$SW_GPU_STAGE/math/usr" \
   -D FFTW3_DIR="$SW_GPU_STAGE/math/usr" \
   -D ScaLAPACK_LIBRARY="$SW_GPU_STAGE/math/usr/lib/x86_64-linux-gnu/libscalapack-openmpi.so" \
   -D COMMIT_INFO=OFF -D BUILD_TESTING=OFF -D ENABLE_LIBXC=OFF
 cmake --build "$SW_GPU_STAGE/abacus_build" -j8
 "$SW_GPU_STAGE/abacus_build/abacus_pw_serial" --version
' > build.log 2>&1
