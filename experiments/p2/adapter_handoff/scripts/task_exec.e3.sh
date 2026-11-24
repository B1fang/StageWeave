#!/bin/bash
set -euo pipefail
export LD_LIBRARY_PATH="$SW_GPU_STAGE/prefix/lib:/usr/local/lib/python3.10/dist-packages/torch/lib:$SW_GPU_STAGE/math/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH"
mode=$1
shift
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
case "$mode" in
 train|train_cpu) exec python3 "$P2_ROOT/scripts/monitor_run.py" "$mode" python3 -m deepmd --pt train input.json;;
 md) if [[ $# == 0 ]]; then set -- -v restart 0 -in input.lammps; fi; export LAMMPS_PLUGIN_PATH="$SW_GPU_STAGE/prefix/lib/deepmd_lmp"; exec python3 "$P2_ROOT/scripts/monitor_run.py" "$mode" "$SW_GPU_STAGE/prefix/bin/lmp" "$@";;
 fp_*) exec python3 "$P2_ROOT/scripts/monitor_run.py" "$mode" "$SW_GPU_STAGE/abacus_build/abacus_pw_serial";;
 *) exit 2;;
esac
