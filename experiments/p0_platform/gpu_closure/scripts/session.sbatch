#!/bin/bash
#SBATCH --job-name=sw_gpu_closure
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --gres=dcu:1
#SBATCH --mem=24G
#SBATCH --time=01:00:00
#SBATCH --output=gpu_closure_%j.out
#SBATCH --error=gpu_closure_%j.err
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
export SW_ROOT="$PWD"
export SW_GPU_RUN="$SW_ROOT/gpu_closure_$SLURM_JOB_ID"
export SW_GPU_STAGE="/tmp/sw_gpu_closure_$SLURM_JOB_ID"
mkdir -p "$SW_GPU_RUN/queue" "$SW_GPU_RUN/results" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog"
module load singularity/3.7.3 compiler/dtk/26.04
scontrol show job "$SLURM_JOB_ID" > "$SW_GPU_RUN/allocation.txt"
cp "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
sha256sum -c - <<CHECK > "$SW_GPU_RUN/image_integrity.txt"
698266143980e559a242ba55661f9c9d5bd972b2279b83207e9af347a89024ad  $SW_GPU_STAGE/vendor.sqsh
CHECK
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/deepmd_kit-3.1.2.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_ROOT/gpu_container_exec.sh" "$SW_GPU_STAGE/"
cp "$SW_ROOT/vendor_env.sh" "$SW_GPU_STAGE/"
printf '%s\n' "$SW_GPU_RUN" > "$SW_ROOT/active_gpu_closure.txt"
deadline=$((SECONDS + 3450))
while (( SECONDS < deadline )); do
  for script in "$SW_GPU_RUN"/queue/*.sh; do
    [[ -f "$script" ]] || continue
    task=$(basename "$script" .sh)
    [[ ! -e "$SW_GPU_RUN/results/$task.exit" ]] || continue
    mkdir -p "$SW_GPU_RUN/results/$task"
    cp "$script" "$SW_GPU_RUN/results/$task/source.used.sh"
    date -u > "$SW_GPU_RUN/results/$task.start"
    rc=0
    (cd "$SW_GPU_RUN/results/$task"; timeout 2400 bash "$script") > "$SW_GPU_RUN/results/$task.log" 2>&1 || rc=$?
    echo "$rc" > "$SW_GPU_RUN/results/$task.exit"
    date -u > "$SW_GPU_RUN/results/$task.end"
  done
  [[ ! -e "$SW_GPU_RUN/STOP" ]] || break
  sleep 2
done
