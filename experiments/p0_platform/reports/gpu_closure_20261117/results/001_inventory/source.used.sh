#!/bin/bash
set -euo pipefail
srun --exclusive --exact --mpi=none -n1 -c8 --mem=20G --gres=dcu:1 bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash -c '
  python3 -c "import torch;print(torch.__version__,torch.version.hip,torch.cuda.is_available(),torch.compiled_with_cxx11_abi());print(torch.utils.cmake_prefix_path)"
  command -v cmake g++ ninja
  cmake --version
  ls -ld /public/home/scnethpc26111/lammps-bw-20261015/*
' > vendor_inventory.txt 2>&1
srun --exclusive --exact --mpi=none -n1 -c8 --mem=20G --gres=dcu:1 singularity exec --cleanenv --bind /opt/hyhal:/opt/hyhal:ro /public/software/apps/sag-tool/matsoft/abacus/abacus.sif bash -c '
  command -v abacus
  abacus --version
  ldd "$(command -v abacus)"
  ls /opt /usr/local
  env | sort | grep -E "PATH|HIP|ROCM"
' > abacus_inventory.txt 2>&1
