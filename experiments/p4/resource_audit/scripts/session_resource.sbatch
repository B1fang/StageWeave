#!/bin/bash
# Parameterized P4 resource experiment. Resource values are supplied by sbatch
# command-line options; this file deliberately has no fixed CPU/GRES request.
#SBATCH --job-name=sw_resource
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --time=04:00:00
#SBATCH --output=resource_%j.out
#SBATCH --error=resource_%j.err
set -euo pipefail
: "${SW_DCUS:?set SW_DCUS}"
: "${SW_STRATEGY:?set SW_STRATEGY}"
export SW_CPUS="${SW_CPUS:-$((8*SW_DCUS))}"
export SW_MEM_MIB="${SW_MEM_MIB:-$((20480*SW_DCUS))}"
export P4_SYSTEMS="${P4_SYSTEMS:-8}"
export P4_MD_PER_SYSTEM="${P4_MD_PER_SYSTEM:-4}"
export SW_FP_DCU="${SW_FP_DCU:-1}"
export SW_REPEAT="${SW_REPEAT:-1}"
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export P4_ROOT=$SLURM_SUBMIT_DIR/stageweave_p4
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
export P4_RUN=$SLURM_SUBMIT_DIR/results/resource_${SLURM_JOB_ID}_${SW_STRATEGY}_${SW_DCUS}_r${SW_REPEAT}
export P2_RUN=$P4_RUN
export SW_GPU_RUN=$P4_RUN
export SW_GPU_STAGE=/tmp/sw_resource_$SLURM_JOB_ID
mkdir -p "$P4_RUN" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/abacus_build" "$SW_GPU_STAGE/cache/torch/kernels"
trap 'rm -rf -- "/tmp/sw_resource_$SLURM_JOB_ID" "/tmp/sw_p0_$SLURM_JOB_ID"' EXIT
module load singularity/3.7.3 compiler/dtk/26.04
scontrol show job "$SLURM_JOB_ID" > "$P4_RUN/allocation.txt"
cp "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
sha256sum "$SW_GPU_STAGE/vendor.sqsh" > "$P4_RUN/image.sha256"
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
# The validated P2 ABACUS executable is the extracted binary in the native
# runtime bundle.  It selects CPU or DCU at runtime from the visible device
# environment.  The small runtime_bin/sw_abacus launcher is a GPU-only image
# entry point and must not be used for CPU-FP steps: it exits with
# "Cannot find GPU on this computer!" when the step has no DCU GRES.
ln -s ../export/abacus_pw_serial "$SW_GPU_STAGE/abacus_build/abacus_pw_serial"
source "$P2_ROOT/scripts/cpu_env.sh"
export PYTHONPATH="$SLURM_SUBMIT_DIR:$P4_ROOT:$P2_ROOT/scripts:$PYTHONPATH"
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/gpu_monitor.py" "$P4_RUN/gpu_timeseries.jsonl" "$P4_RUN/GPU_STOP" & monitor=$!
rc=0
/usr/local/python3.12/bin/python3 "$P4_ROOT/scripts/integration_p4.py" > "$P4_RUN/integration.log" 2>&1 || rc=$?
touch "$P4_RUN/GPU_STOP"; wait "$monitor" || true
echo "$rc" > "$P4_RUN/integration.exit"
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,AllocTRES,Elapsed -P > "$P4_RUN/accounting.txt"
du -sk "$SW_GPU_STAGE" "/tmp/sw_p0_$SLURM_JOB_ID" > "$P4_RUN/scratch_sizes.txt" || true
echo "$rc" > "$P4_RUN/final.exit"
exit "$rc"
