#!/bin/bash
# Same fixed P4 allocation as session_p4.sbatch, with the expanded workload.
# Submit from stageweave_p4 so SLURM_SUBMIT_DIR resolves P4_ROOT.
#SBATCH --job-name=stageweave_p4_large
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --gres=dcu:2
#SBATCH --mem=40G
#SBATCH --time=04:00:00
#SBATCH --output=p4_large_%j.out
#SBATCH --error=p4_large_%j.err
export P4_SYSTEMS=8
export P4_MD_PER_SYSTEM=4
exec bash "$SLURM_SUBMIT_DIR/scripts/session_p4.sbatch"
