#!/bin/bash
#SBATCH --job-name=stageweave_p3c_smoke
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --gres=dcu:2
#SBATCH --mem=16G
#SBATCH --time=00:20:00
#SBATCH --output=p3c_smoke_%j.out
#SBATCH --error=p3c_smoke_%j.err
set -euo pipefail
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export P3_ROOT=/public/home/scnethpc26111/stageweave_p3c
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
export P3A5_RUN=/public/home/scnethpc26111/stageweave_p3a5/run_1162830
export P3C_RUN=$SLURM_SUBMIT_DIR/run_$SLURM_JOB_ID
export P2_RUN=$P3C_RUN
export P3B_HISTORY=/public/home/scnethpc26111/stageweave_p3b/run_1162362/task_summary.json
export SW_GPU_RUN=$P3C_RUN; export SW_GPU_STAGE=/tmp/sw_p3c_$SLURM_JOB_ID
mkdir -p "$P3C_RUN" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/abacus_build" "$SW_GPU_STAGE/cache/torch/kernels"
trap 'rm -rf /tmp/sw_p3c_$SLURM_JOB_ID /tmp/sw_p0_$SLURM_JOB_ID' EXIT
module load singularity/3.7.3 compiler/dtk/26.04
cp "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
ln -s ../export/abacus_pw_serial "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
source "$P2_ROOT/scripts/cpu_env.sh"; export PYTHONPATH="$P3_ROOT:$P2_ROOT/scripts:$SLURM_SUBMIT_DIR:$PYTHONPATH"
/usr/local/python3.12/bin/python3 "$P3_ROOT/scripts/smoke_joint.py" > "$P3C_RUN/smoke.log" 2>&1
