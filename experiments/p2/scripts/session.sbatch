#!/bin/bash
#SBATCH --job-name=stageweave_p2
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --gres=dcu:2
#SBATCH --mem=40G
#SBATCH --time=02:00:00
#SBATCH --output=p2_%j.out
#SBATCH --error=p2_%j.err
set -euo pipefail
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export P2_ROOT=$SLURM_SUBMIT_DIR
export P2_RUN=$P2_ROOT/run_$SLURM_JOB_ID
export SW_GPU_RUN=$P2_RUN
export SW_GPU_STAGE=/tmp/sw_p2_$SLURM_JOB_ID
mkdir -p "$P2_RUN/queue" "$P2_RUN/results" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/abacus_build" "$SW_GPU_STAGE/cache/torch/kernels"
trap 'rm -rf -- "/tmp/sw_p2_$SLURM_JOB_ID" "/tmp/sw_p0_$SLURM_JOB_ID"' EXIT
module load singularity/3.7.3 compiler/dtk/26.04
scontrol show job "$SLURM_JOB_ID" > "$P2_RUN/allocation.txt"
cp "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
sha256sum "$SW_GPU_STAGE/vendor.sqsh" > "$P2_RUN/image.sha256"
sha256sum -c - <<CHECK > "$P2_RUN/image_integrity.txt"
698266143980e559a242ba55661f9c9d5bd972b2279b83207e9af347a89024ad  $SW_GPU_STAGE/vendor.sqsh
CHECK
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
ln -s ../export/abacus_pw_serial "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
printf '%s\n' "$P2_RUN" > "$P2_ROOT/active_run.txt"
for ((count=0;count<3500;count++)); do
 for f in "$P2_RUN"/queue/*.sh; do
  [[ -f "$f" ]] || continue
  name=$(basename "$f" .sh)
  [[ ! -f "$P2_RUN/results/$name.exit" ]] || continue
  mkdir -p "$P2_RUN/results/$name"
  cp "$f" "$P2_RUN/results/$name/source.used.sh"
  rc=0
  (cd "$P2_RUN/results/$name"; timeout 3000 bash "$f") > "$P2_RUN/results/$name.log" 2>&1 || rc=$?
  echo "$rc" > "$P2_RUN/results/$name.exit"
 done
 [[ ! -f "$P2_RUN/STOP" ]] || break
 sleep 2
done
