#!/bin/bash
set -euo pipefail
exec srun --exclusive --exact --mpi=none -N1 -n1 -c4 --mem=8G --gres=dcu:1 --cpu-bind=cores bash "$P2_ROOT/scripts/gpu_container_exec.sh" bash "$P2_ROOT/scripts/task_exec.sh" md "$@"
