#!/bin/bash
# P7 FP cost-model calibration (ABACUS PW, Si16..Si128, 8/16 ranks, 1 vs 2 nodes).
#SBATCH --job-name=p7_fp_calib
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=16
#SBATCH --mem=60G
# Partition QoS: at least one DCU, at most 16 CPUs per DCU, at most 3888 MiB per CPU.
#SBATCH --gres=dcu:1
#SBATCH --time=02:30:00
#SBATCH --output=p7_calib_%j.out
#SBATCH --error=p7_calib_%j.err
set -euo pipefail
ROOT="$SLURM_SUBMIT_DIR"            # ~/stageweave_p6 (ABACUS build, site packages)
export P6_ROOT="$ROOT"
OUT="$ROOT/results/p7_fp_calib_${SLURM_JOB_ID}"; mkdir -p "$OUT"
# cpu_env.sh sets -u and reads SW_ROOT: export it before sourcing.
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
source /public/home/scnethpc26111/stageweave_p2/scripts/cpu_env.sh
export PYTHONPATH="$ROOT/provisioning/site:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$ROOT/provisioning/site/h5py.libs:${LD_LIBRARY_PATH:-}"
FP_TASK="$ROOT/results/p6_1376489/native/iter.000000/02.fp/task.000.000000"
scontrol show job "$SLURM_JOB_ID" > "$OUT/allocation.txt"
/usr/local/python3.12/bin/python3 "$ROOT/scripts/fp_calib.py" "$OUT" "$FP_TASK" > "$OUT/calib.log" 2>&1
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,Elapsed,NodeList -P > "$OUT/accounting.txt"
