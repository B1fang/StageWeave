#!/bin/bash
# P7 FP calibration on two EXCLUSIVE nodes (StageWeave's design target).
#SBATCH --job-name=p7_fp_calib2
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --exclusive
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=128
#SBATCH --mem=480G
# Whole node: 128 CPUs / 8 DCUs = 16 CPUs per DCU (partition QoS maximum).
#SBATCH --gres=dcu:8
#SBATCH --time=03:00:00
#SBATCH --output=p7_calib2_%j.out
#SBATCH --error=p7_calib2_%j.err
set -euo pipefail
export P6_ROOT="$SLURM_SUBMIT_DIR"
OUT="$P6_ROOT/results/p7_fp_calib2_${SLURM_JOB_ID}"; mkdir -p "$OUT"
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116   # before cpu_env.sh (set -u)
source /public/home/scnethpc26111/stageweave_p2/scripts/cpu_env.sh
export PYTHONPATH="$P6_ROOT/provisioning/site:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$P6_ROOT/provisioning/site/h5py.libs:${LD_LIBRARY_PATH:-}"
scontrol show job "$SLURM_JOB_ID" > "$OUT/allocation.txt"
for n in $(scontrol show hostnames "$SLURM_JOB_NODELIST"); do scontrol show node "$n" | grep -E "NodeName|CPUAlloc|CPULoad" >> "$OUT/nodes_at_start.txt"; done
/usr/local/python3.12/bin/python3 "$P6_ROOT/scripts/fp_calib2.py" "$OUT" \
  "$P6_ROOT/results/p6_1376489/native/iter.000000/02.fp/task.000.000000" > "$OUT/calib.log" 2>&1
for n in $(scontrol show hostnames "$SLURM_JOB_NODELIST"); do scontrol show node "$n" | grep -E "NodeName|CPUAlloc|CPULoad" >> "$OUT/nodes_at_end.txt"; done
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,Elapsed,NodeList -P > "$OUT/accounting.txt"
