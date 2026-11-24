#!/bin/bash
#SBATCH --job-name=stageweave_p5f
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --nodelist=f11r4n[12,14]
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=20G
#SBATCH --gres=dcu:1
#SBATCH --time=00:20:00
#SBATCH --output=p5f_%j.out
#SBATCH --error=p5f_%j.err

set -euo pipefail
ROOT="${SLURM_SUBMIT_DIR}"
export SW_ROOT_P5="$ROOT"
export SW_CASE="$ROOT/results/p5f_${SLURM_JOB_ID}"
export SW_DPGEN_CAPTURE="$ROOT/results/p5e_1198426/stageweave/capture_md.json"
export SW_GPU_STAGE="$ROOT/results/p5e_1198426/shared_stage"
export SW_GPU_RUN="$SW_CASE"
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116

module load singularity/3.7.3 compiler/dtk/26.04
source "$P2_ROOT/scripts/cpu_env.sh"
export PYTHONPATH="$ROOT/provisioning/site:$ROOT:$P2_ROOT/scripts:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$ROOT/provisioning/site/h5py.libs:${LD_LIBRARY_PATH:-}"

mkdir -p "$SW_CASE"
scontrol show job "$SLURM_JOB_ID" > "$SW_CASE/allocation.txt"
/usr/local/python3.12/bin/python3 "$ROOT/scripts/p5f_relayout.py" \
  > "$SW_CASE/result.json" 2> "$SW_CASE/result.err"
printf '0\n' > "$SW_CASE/final.exit"
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,Elapsed,AllocTRES -P \
  > "$SW_CASE/accounting.txt" || true
