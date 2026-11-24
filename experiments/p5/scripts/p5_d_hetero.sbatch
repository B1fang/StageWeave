#!/bin/bash
# Real P5-D acceptance: one Task, one heterogeneous two-node MPI Job Step.
# This is a CPU-only runtime test; no DP-GEN input is changed or consumed.
#SBATCH --job-name=stageweave_p5d_hetero
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=2
#SBATCH --mem=16G
# The partition QoS requires at least one DCU per allocation.  The MPI Task
# itself uses the one DCU on each component; its CPU/memory fragments differ.
#SBATCH --gres=dcu:1
#SBATCH --time=00:20:00
#SBATCH --output=p5d_%j.out
#SBATCH --error=p5d_%j.err
set -euo pipefail
module load compiler/dtk/26.04 compiler/gcc/12.2.0 mpi/openmpi/4.1.8/gcc-12.2.0/shca
# The vendor nodes do not expose the default OpenMPI shared-memory backing
# directory to a Job Step.  Keep the MPI runtime on Slurm's writable tmpfs
# and use TCP for the inter-rank transport in this diagnostic Task.
export OMPI_MCA_orte_tmpdir_base="/tmp/stageweave_p5_ompi_${SLURM_JOB_ID}"
export OMPI_MCA_opal_tmpdir_base="$OMPI_MCA_orte_tmpdir_base"
export OMPI_MCA_btl=self,tcp
# OpenMPI loads MCA components from a separate plugin directory; make it
# visible to ranks launched with `srun --jobid`.
export LD_LIBRARY_PATH="/public/software/mpi/openmpi/openmpi-4.1.8/lib/openmpi:$LD_LIBRARY_PATH"
export OMPI_MCA_shmem=mmap
export OMPI_MCA_mca_base_component_path="/public/software/mpi/openmpi/openmpi-4.1.8/lib/openmpi"
export OMPI_MCA_mca_base_component_show_load_errors=1

# Slurm executes a copied batch script from its spool directory, so `$0` is
# not the project path.  SLURM_SUBMIT_DIR remains the caller's shared path.
if [[ "$(basename "$SLURM_SUBMIT_DIR")" == "stageweave_p5" ]]; then
  ROOT="$SLURM_SUBMIT_DIR"
else
  ROOT="$SLURM_SUBMIT_DIR/stageweave_p5"
fi
CASE="$ROOT/results/p5d_hetero_${SLURM_JOB_ID}"
mkdir -p "$CASE/task"
export PYTHONPATH="$ROOT/provisioning/site:$ROOT"
export P5_CASE="$CASE"

exec /usr/local/python3.12/bin/python3 "$ROOT/scripts/p5_d_hetero.py"
