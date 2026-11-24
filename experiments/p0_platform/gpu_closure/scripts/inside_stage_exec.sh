#!/bin/bash
set -euo pipefail
export LD_LIBRARY_PATH="$SW_GPU_STAGE/prefix/lib:/usr/local/lib/python3.10/dist-packages/torch/lib:$SW_GPU_STAGE/math/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH"
stage=$1
shift
case "$stage" in
 train)
   exec python3 -m deepmd "$@"
   ;;
 model_devi)
   # Use LAMMPS's official automatic plugin loading from a directory.
   export LAMMPS_PLUGIN_PATH="$SW_GPU_STAGE/prefix/lib/deepmd_lmp"
   export SW_HIP_COUNTER_FILE="$PWD/hip_launches.json"
   export LD_PRELOAD="$SW_GPU_STAGE/libhip_launch_counter.so"
   exec "$SW_GPU_STAGE/prefix/bin/lmp" "$@"
   ;;
 fp)
   export SW_HIP_COUNTER_FILE="$PWD/hip_launches.json"
   export LD_PRELOAD="$SW_GPU_STAGE/libhip_launch_counter.so"
   exec "$SW_GPU_STAGE/abacus_build/abacus_pw_serial" "$@"
   ;;
 *) exit 2;;
esac
