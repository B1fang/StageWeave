#!/bin/bash
#SBATCH --job-name=sw_gpu_replay
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --gres=dcu:1
#SBATCH --mem=24G
#SBATCH --time=00:30:00
#SBATCH --output=gpu_replay_%j.out
#SBATCH --error=gpu_replay_%j.err
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
export SW_ROOT="$PWD"
export SW_GPU_RUN="$SW_ROOT/gpu_replay_$SLURM_JOB_ID"
export SW_GPU_STAGE="/tmp/sw_gpu_replay_$SLURM_JOB_ID"
cleanup() {
  rm -rf -- "/tmp/sw_gpu_replay_${SLURM_JOB_ID}" "/tmp/sw_p0_${SLURM_JOB_ID}"
}
trap cleanup EXIT
archive="${SW_GPU_ARCHIVE:-$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz}"
mkdir -p "$SW_GPU_RUN" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/abacus_build"
module load singularity/3.7.3 compiler/dtk/26.04
scontrol show job "$SLURM_JOB_ID" > "$SW_GPU_RUN/allocation.txt"
cp "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
sha256sum -c - <<CHECK > "$SW_GPU_RUN/image_integrity.txt"
698266143980e559a242ba55661f9c9d5bd972b2279b83207e9af347a89024ad  $SW_GPU_STAGE/vendor.sqsh
CHECK
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
sha256sum -c - <<CHECK > "$SW_GPU_RUN/runtime_integrity.txt"
c98c4aafed78031bebeba96a399c3822dc73a05837bab00e57a0f0f97c316c3d  $archive
CHECK
tar -xzf "$archive" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/gpu_container_exec.sh" "$SW_GPU_STAGE/"
cp "$SW_GPU_STAGE/export/vendor_env.sh" "$SW_GPU_STAGE/"
cp "$SW_GPU_STAGE/export/inside_stage_exec.sh" "$SW_GPU_STAGE/"
cp "$SW_GPU_STAGE/export/libhip_launch_counter.so" "$SW_GPU_STAGE/"
ln -s ../export/abacus_pw_serial "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
# The proven driver creates a fresh case and validates every computation stage.
bash "$SW_ROOT/006_gpu_dpgen.sh" > "$SW_GPU_RUN/controller.log" 2>&1
