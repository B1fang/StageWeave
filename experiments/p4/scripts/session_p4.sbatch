#!/bin/bash
#SBATCH --job-name=stageweave_p4
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --gres=dcu:2
#SBATCH --mem=40G
#SBATCH --time=02:00:00
#SBATCH --output=p4_%j.out
#SBATCH --error=p4_%j.err
set -euo pipefail
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export P4_ROOT=$SLURM_SUBMIT_DIR
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
export P4_RUN=$P4_ROOT/run_$SLURM_JOB_ID
export P2_RUN=$P4_RUN
export SW_GPU_RUN=$P4_RUN
export SW_GPU_STAGE=/tmp/sw_p4_$SLURM_JOB_ID
mkdir -p "$P4_RUN" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/abacus_build" "$SW_GPU_STAGE/cache/torch/kernels"
trap 'rm -rf -- "/tmp/sw_p4_$SLURM_JOB_ID" "/tmp/sw_p0_$SLURM_JOB_ID"' EXIT
module load singularity/3.7.3 compiler/dtk/26.04
scontrol show job "$SLURM_JOB_ID" > "$P4_RUN/allocation.txt"
cp "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
sha256sum "$SW_GPU_STAGE/vendor.sqsh" > "$P4_RUN/image.sha256"
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
ln -s ../export/abacus_pw_serial "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
source "$P2_ROOT/scripts/cpu_env.sh"
export PYTHONPATH="$P4_ROOT:$P2_ROOT/scripts:$PYTHONPATH"
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/gpu_monitor.py" "$P4_RUN/gpu_timeseries.jsonl" "$P4_RUN/GPU_STOP" & monitor=$!
rc=0
/usr/local/python3.12/bin/python3 "$P4_ROOT/scripts/integration_p4.py" > "$P4_RUN/integration.log" 2>&1 || rc=$?
touch "$P4_RUN/GPU_STOP"; wait "$monitor"
echo "$rc" > "$P4_RUN/integration.exit"
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,AllocTRES,Elapsed -P > "$P4_RUN/accounting_before_exit.txt"
du -sk "$SW_GPU_STAGE" "/tmp/sw_p0_$SLURM_JOB_ID" > "$P4_RUN/scratch_sizes.txt"
echo "$rc" > "$P4_RUN/final.exit"
exit "$rc"
