#!/bin/bash
set -euo pipefail
srun --exclusive --exact --mpi=none -n1 -c8 --mem=20G --gres=dcu:1 bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash -c '
 set -euo pipefail
 tar -xzf /public/home/scnethpc26111/lammps-bw-20261015/lammps-stable_29Aug2024_update2.tar.gz -C "$SW_GPU_STAGE"
 lmp_src="$SW_GPU_STAGE/lammps-stable_29Aug2024_update2"
 abi=$(python3 -c "import torch;print(int(torch.compiled_with_cxx11_abi()))")
 cmake -S "$lmp_src/cmake" -B "$SW_GPU_STAGE/lammps_build" -G Ninja \
   -D CMAKE_BUILD_TYPE=Release -D BUILD_MPI=OFF -D BUILD_OMP=OFF \
   -D BUILD_SHARED_LIBS=ON -D PKG_PLUGIN=ON \
   -D CMAKE_CXX_FLAGS="-D_GLIBCXX_USE_CXX11_ABI=$abi" \
   -D CMAKE_INSTALL_PREFIX="$SW_GPU_STAGE/prefix" -D LAMMPS_INSTALL_RPATH=ON
 cmake --build "$SW_GPU_STAGE/lammps_build" -j8
 cmake --install "$SW_GPU_STAGE/lammps_build"
 cmake -S "$SW_GPU_STAGE/deepmd_kit-3.1.2/source" -B "$SW_GPU_STAGE/deepmd_build" -G Ninja \
   -D CMAKE_BUILD_TYPE=Release -D ENABLE_PYTORCH=ON -D USE_PT_PYTHON_LIBS=TRUE \
   -D ENABLE_TENSORFLOW=OFF -D USE_ROCM_TOOLKIT=OFF -D USE_CUDA_TOOLKIT=OFF \
   -D BUILD_TESTING=OFF -D CMAKE_DISABLE_FIND_PACKAGE_MPI=TRUE \
   -D CMAKE_INSTALL_PREFIX="$SW_GPU_STAGE/prefix" -D LAMMPS_SOURCE_ROOT="$lmp_src"
 cmake --build "$SW_GPU_STAGE/deepmd_build" -j4
 cmake --install "$SW_GPU_STAGE/deepmd_build"
 "$SW_GPU_STAGE/prefix/bin/lmp" -h
' > build.log 2>&1
