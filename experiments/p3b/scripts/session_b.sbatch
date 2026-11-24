#!/bin/bash
#SBATCH --job-name=stageweave_p3b
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --gres=dcu:2
#SBATCH --mem=40G
#SBATCH --time=01:30:00
#SBATCH --output=p3b_%j.out
#SBATCH --error=p3b_%j.err
set -euo pipefail
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export P3_ROOT=$SLURM_SUBMIT_DIR
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
export P3B_ROOT=$P3_ROOT
export P3_RUN=$P3_ROOT/run_$SLURM_JOB_ID
export P2_RUN=$P3_RUN
export SW_GPU_RUN=$P3_RUN
export SW_GPU_STAGE=/tmp/sw_p3b_$SLURM_JOB_ID
export P3B_HISTORY=/public/home/scnethpc26111/stageweave_p3a/run_1160474/task_summary.json
mkdir -p "$P3_RUN" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/abacus_build" "$SW_GPU_STAGE/cache/torch/kernels"
trap 'rm -rf -- "/tmp/sw_p3b_$SLURM_JOB_ID" "/tmp/sw_p0_$SLURM_JOB_ID"' EXIT
module load singularity/3.7.3 compiler/dtk/26.04
scontrol show job "$SLURM_JOB_ID" > "$P3_RUN/allocation.txt"
cp "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
sha256sum "$SW_GPU_STAGE/vendor.sqsh" > "$P3_RUN/image.sha256"
sha256sum -c - <<CHECK > "$P3_RUN/image_integrity.txt"
698266143980e559a242ba55661f9c9d5bd972b2279b83207e9af347a89024ad  $SW_GPU_STAGE/vendor.sqsh
CHECK
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
ln -s ../export/abacus_pw_serial "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
printf '%s\n' "$P3_RUN" > "$P3_ROOT/active_run.txt"
source "$P2_ROOT/scripts/cpu_env.sh"
export PYTHONPATH="$P3_ROOT:$P2_ROOT/scripts:$PYTHONPATH"
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/gpu_monitor.py" "$P3_RUN/gpu_timeseries.jsonl" "$P3_RUN/GPU_STOP" & gpu_monitor=$!
rc=0
/usr/local/python3.12/bin/python3 "$P3_ROOT/scripts/integration_b.py" > "$P3_RUN/integration.log" 2>&1 || rc=$?
touch "$P3_RUN/GPU_STOP"; wait "$gpu_monitor"
echo "$rc" > "$P3_RUN/integration.exit"
if [[ "$rc" == 0 ]]; then
 /usr/local/python3.12/bin/python3 "$P3_ROOT/scripts/verify_b.py" "$P3_RUN" > "$P3_RUN/verify.log" 2>&1 || rc=$?
fi
echo "$rc" > "$P3_RUN/final.exit"
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,AllocTRES,Elapsed -P > "$P3_RUN/accounting_before_exit.txt"
du -sk "$SW_GPU_STAGE" "/tmp/sw_p0_$SLURM_JOB_ID" > "$P3_RUN/scratch_sizes.txt"
exit "$rc"
