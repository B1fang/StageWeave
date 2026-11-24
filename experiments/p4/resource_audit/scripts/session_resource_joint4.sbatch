#!/bin/bash
# One configuration-credible 4-DCU Joint regression.
# Keep the allocation request in the batch header so it is visible in
# ReqTRES/AllocTRES independently of StageWeave's SW_* ledger variables.
#SBATCH --job-name=sw_joint4_credible
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=80G
#SBATCH --gres=dcu:4
#SBATCH --time=04:00:00
#SBATCH --output=resource_%j.out
#SBATCH --error=resource_%j.err
set -euo pipefail
export SW_DCUS=4
export SW_CPUS=32
export SW_MEM_MIB=81920
export SW_STRATEGY=joint
export SW_REPEAT=1
exec bash "$SLURM_SUBMIT_DIR/stageweave_resource/scripts/session_resource.sbatch"
