#!/bin/bash
# P7 interference calibration v2: NFS vs node-local tmpfs, widths, mixed sizes, FP-MD (fixed).
#SBATCH --job-name=p7_interf2
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --exclusive
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=128
#SBATCH --mem=480G
# Whole node: 128 CPUs / 8 DCUs = 16 CPUs per DCU (partition QoS maximum).
#SBATCH --gres=dcu:8
#SBATCH --time=02:00:00
#SBATCH --output=p7_interf2_%j.out
#SBATCH --error=p7_interf2_%j.err
set -euo pipefail
export P6_ROOT="$SLURM_SUBMIT_DIR"
OUT="$P6_ROOT/results/p7_interf2_${SLURM_JOB_ID}"; mkdir -p "$OUT"
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116   # before cpu_env.sh (set -u)
export SW_GPU_STAGE="$OUT/shared_stage" SW_GPU_RUN="$OUT"
mkdir -p "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/cache/torch/kernels"
module load singularity/3.7.3 compiler/dtk/26.04
ln -sfn "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
source /public/home/scnethpc26111/stageweave_p2/scripts/cpu_env.sh
export PYTHONPATH="$P6_ROOT/provisioning/site:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$P6_ROOT/provisioning/site/h5py.libs:${LD_LIBRARY_PATH:-}"
scontrol show job "$SLURM_JOB_ID" > "$OUT/allocation.txt"
scontrol show node "$SLURM_JOB_NODELIST" | grep -E "NodeName|CPUAlloc|CPULoad" > "$OUT/node_at_start.txt"
P6R="$P6_ROOT/results/p6_1376489/native/iter.000000"
rc=0
/usr/local/python3.12/bin/python3 "$P6_ROOT/scripts/fp_calib4.py" "$OUT" "$P6R/02.fp/task.000.000000" \
  "$P6R/01.model_devi/task.002.000000" > "$OUT/calib.log" 2>&1 || rc=$?
scontrol show node "$SLURM_JOB_NODELIST" | grep -E "NodeName|CPUAlloc|CPULoad" > "$OUT/node_at_end.txt"
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,Elapsed -P > "$OUT/accounting.txt"
rm -rf "$SW_GPU_STAGE"
exit $rc
