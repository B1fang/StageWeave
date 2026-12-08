#!/bin/bash
# P6 calibration smoke (toy scale): two-node allocation, P6_ITERS DP-GEN
# iterations per case, cases native (Controlled Baseline), fifo, joint
# (+relayout).  Also re-runs the MPI ABACUS numerical check on one node and
# across both nodes.  Not a performance benchmark.
#SBATCH --job-name=stageweave_p6
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=24
#SBATCH --mem=90G
# Partition QoS: at least one DCU, at most 16 CPUs per DCU, at most 3888 MiB per CPU.
#SBATCH --gres=dcu:2
#SBATCH --time=04:00:00
#SBATCH --output=p6_%j.out
#SBATCH --error=p6_%j.err
set -euo pipefail
ROOT="$SLURM_SUBMIT_DIR"
[[ "$(basename "$ROOT")" == "stageweave_p6" ]] || { echo "submit from ~/stageweave_p6" >&2; exit 64; }
export P6_ROOT="$ROOT"
export P6_RUN="$ROOT/results/p6_${SLURM_JOB_ID}"
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
# Task cwds and the vendor runtime live on the shared filesystem so every
# rank of a cross-node Job Step sees the same tree.
export SW_GPU_STAGE="$P6_RUN/shared_stage"
# Read by the vendor container wrapper (gpu_container_exec.sh).
export SW_GPU_RUN="$P6_RUN"
export P6_ITERS="${P6_ITERS:-2}"
export P6_CASES="${P6_CASES:-native,fifo,joint}"
mkdir -p "$P6_RUN" "$SW_GPU_STAGE/python" "$SW_GPU_STAGE/hylog" "$SW_GPU_STAGE/cache/torch/kernels"
module load singularity/3.7.3 compiler/dtk/26.04
# The 8.1 GiB image is immutable: link it, never copy it per run.
ln -sfn "$SW_ROOT/vendor_hygon.sqsh" "$SW_GPU_STAGE/vendor.sqsh"
tar -xzf "$SW_ROOT/vendor_python.tar.gz" -C "$SW_GPU_STAGE/python"
tar -xzf "$SW_ROOT/gpu_closure_1145823/gpu_native_runtime.tar.gz" -C "$SW_GPU_STAGE"
cp "$SW_GPU_STAGE/export/"{vendor_env.sh,gpu_container_exec.sh,inside_stage_exec.sh,libhip_launch_counter.so} "$SW_GPU_STAGE/"
source "$P2_ROOT/scripts/cpu_env.sh"
export PYTHONPATH="$ROOT/provisioning/site:$ROOT:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$ROOT/provisioning/site/h5py.libs:${LD_LIBRARY_PATH:-}"
PY=/usr/local/python3.12/bin/python3
scontrol show job "$SLURM_JOB_ID" > "$P6_RUN/allocation.txt"
sha256sum "$ROOT"/scripts/* > "$P6_RUN/scripts.sha256"
(cd "$ROOT" && find taskbridge -name '*.py' -not -path '*/tests/*' | sort | xargs sha256sum) > "$P6_RUN/taskbridge.sha256"

# 1. MPI ABACUS numerical check (diagnostic; recorded, does not gate the run).
CHECK="$P6_RUN/abacus_check"; mkdir -p "$CHECK"; ln -s "$ROOT/abacus_mpi/bin" "$CHECK/bin"
P6_CHECK_NODES=1 $PY "$ROOT/scripts/abacus_check.py" "$CHECK" 4 8 > "$CHECK/nodes1.log" 2>&1 || echo "abacus check nodes=1 failed" >&2
# Cross-node teardown hangs were intermittent (jobs 1376026/1376216): repeat the
# two-node run and bound it, so a hang is caught here and not mid-workflow.
# Diagnosis job 1376419: ob1/TCP 15/15 OK; UCX/IB hung 3/15.  Only a hang (rc 124)
# stops the workflow; a rare startup failure is recorded and left to Task retry.
for rep in 1 2 3 4 5; do
  P6_CHECK_NODES=2 P6_CHECK_TAG="_rep$rep" timeout 300 $PY "$ROOT/scripts/abacus_check.py" "$CHECK" 8 \
    > "$CHECK/nodes2_rep$rep.log" 2>&1 && rc=0 || rc=$?
  echo "rep $rep rc=$rc" >> "$CHECK/nodes2_summary.txt"
  if [[ $rc -eq 124 ]]; then echo "cross-node ABACUS hung (rep $rep); not running workflow" >&2; exit 75; fi
done

# 2. Workflow cases.
rc=0
$PY "$ROOT/scripts/integration_p6.py" > "$P6_RUN/integration.log" 2>&1 || rc=$?
echo "$rc" > "$P6_RUN/integration.exit"

# 3. Scientific equivalence against the Controlled Baseline.
vrc=0
$PY "$ROOT/scripts/verify_p6.py" "$P6_RUN" "$P6_ITERS" > "$P6_RUN/verify.log" 2>&1 || vrc=$?
echo "$vrc" > "$P6_RUN/verify.exit"
sacct -j "$SLURM_JOB_ID" --format=JobID,JobName%30,State,ExitCode,AllocTRES%60,NodeList,Start,End,Elapsed -P \
  > "$P6_RUN/accounting_before_exit.txt"
exit "$rc"
