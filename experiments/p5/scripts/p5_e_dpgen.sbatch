#!/bin/bash
# P5-E candidate acceptance: a real DP-GEN Train -> MD -> Select -> FP
# iteration with StageWeave owning every captured Task in a two-node pool.
# This is one validation run; it is not a performance benchmark.
#SBATCH --job-name=stageweave_p5e
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=20G
#SBATCH --gres=dcu:1
#SBATCH --time=02:00:00
#SBATCH --output=p5e_%j.out
#SBATCH --error=p5e_%j.err
set -euo pipefail
if [[ "$(basename "$SLURM_SUBMIT_DIR")" == "stageweave_p5" ]]; then
  ROOT="$SLURM_SUBMIT_DIR"
else
  ROOT="$SLURM_SUBMIT_DIR/stageweave_p5"
fi
P5_RUN="$ROOT/results/p5e_${SLURM_JOB_ID}"
export P4_ROOT="$ROOT"
export P4_RUN="$P5_RUN"
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
export P2_RUN="$P5_RUN"
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export SW_GPU_RUN="$P5_RUN"
# The DP-GEN Task cwd and vendor image are on the shared filesystem so every
# rank of a selected Job Step sees the same staged input/output tree.
export SW_GPU_STAGE="$P5_RUN/shared_stage"
export P4_SYSTEMS=2
export P4_MD_PER_SYSTEM=2
export SW_STRATEGY=fifo
export SW_FP_DCU=1
mkdir -p "$P5_RUN" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/abacus_build" "$SW_GPU_STAGE/cache/torch/kernels"
module load singularity/3.7.3 compiler/dtk/26.04
# The 8.1 GiB image is immutable.  Cache one copy on the shared project
# filesystem and expose it in each run; never copy it once per allocation.
ASSET_ROOT="${P5_ASSET_ROOT:-$ROOT/.p5e_assets}"
mkdir -p "$ASSET_ROOT"
if [[ ! -s "$ASSET_ROOT/vendor_hygon.sqsh" ]]; then
  src_size=$(stat -c '%s' "$SW_ROOT/vendor_hygon.sqsh")
  avail=$(df -Pk "$ASSET_ROOT" | awk 'NR==2 {print $4*1024}')
  (( avail > src_size + 1073741824 )) || { echo "insufficient space for shared vendor image" >&2; exit 74; }
  tmp="$ASSET_ROOT/vendor_hygon.sqsh.$$"
  cp "$SW_ROOT/vendor_hygon.sqsh" "$tmp"
  mv "$tmp" "$ASSET_ROOT/vendor_hygon.sqsh"
fi
ln -sfn "$ASSET_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
sha256sum "$SW_GPU_STAGE/vendor.sqsh" > "$P5_RUN/image.sha256"
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
ln -s ../export/abacus_pw_serial "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
source "$P2_ROOT/scripts/cpu_env.sh"
export PYTHONPATH="$ROOT/provisioning/site:$ROOT:$P2_ROOT/scripts:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$ROOT/provisioning/site/h5py.libs:${LD_LIBRARY_PATH:-}"
scontrol show job "$SLURM_JOB_ID" > "$P5_RUN/allocation.txt"
rc=0
/usr/local/python3.12/bin/python3 "$ROOT/scripts/integration_p5e.py" > "$P5_RUN/integration.log" 2>&1 || rc=$?
echo "$rc" > "$P5_RUN/integration.exit"
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,AllocTRES,Elapsed -P > "$P5_RUN/accounting_before_exit.txt"
echo "$rc" > "$P5_RUN/final.exit"
exit "$rc"
