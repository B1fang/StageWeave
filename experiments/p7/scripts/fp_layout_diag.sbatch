#!/bin/bash
# P7: discriminate why split 4+4 beats one node for ABACUS (see fp_layout_diag.sh).
#SBATCH --job-name=p7_layout_diag
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=120G
# Partition QoS: at least one DCU, at most 16 CPUs per DCU, at most 3888 MiB per CPU.
#SBATCH --gres=dcu:2
#SBATCH --time=01:00:00
#SBATCH --output=p7_layout_%j.out
#SBATCH --error=p7_layout_%j.err
set -uo pipefail
export P6_ROOT="$SLURM_SUBMIT_DIR"
OUT="$P6_ROOT/results/p7_layout_diag_${SLURM_JOB_ID}"
TEMPLATE="$P6_ROOT/results/p7_fp_calib_1376807/si54_np8_N1"   # same rattled Si54 as calibration
bash "$P6_ROOT/scripts/fp_layout_diag.sh" "$OUT" "$TEMPLATE"
