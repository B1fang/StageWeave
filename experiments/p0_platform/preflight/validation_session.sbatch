#!/bin/bash
#SBATCH --job-name=sw_full_validation
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=2
#SBATCH --cpus-per-task=2
#SBATCH --gres=dcu:1
#SBATCH --mem=12G
#SBATCH --time=00:30:00
#SBATCH --output=slurm_%j.out
#SBATCH --error=slurm_%j.err
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
session="$SLURM_SUBMIT_DIR/session_$SLURM_JOB_ID"
mkdir -p "$session/queue" "$session/results"
scontrol show job "$SLURM_JOB_ID" > "$session/allocation.txt"
module load compiler/dtk/26.04 compiler/gcc/12.2.0 mpi/openmpi/4.1.8/gcc-12.2.0/shca singularity/3.7.3
export HWLOC_COMPONENTS=-opencl,-rsmi OMP_NUM_THREADS=1
export OMPI_MCA_mca_base_component_path="$MPI_HOME/lib/openmpi:/public/software/mpi/pmix/4.2.9/lib/pmix"
export SW_ROOT="$SLURM_SUBMIT_DIR"
printf '%s\n' "$session" > "$SLURM_SUBMIT_DIR/active_validation_session.txt"
date -u
hostname
deadline=$((SECONDS + 1680))
while (( SECONDS < deadline )); do
  for script in "$session"/queue/*.sh; do
    [[ -f "$script" ]] || continue
    task=$(basename "$script" .sh)
    [[ ! -e "$session/results/$task.exit" ]] || continue
    mkdir -p "$session/results/$task"
    sha256sum "$script" > "$session/results/$task.source.sha256"
    date -u > "$session/results/$task.start"
    result=0
    (cd "$session/results/$task"; timeout 600 bash "$script") > "$session/results/$task.log" 2>&1 || result=$?
    printf '%s\n' "$result" > "$session/results/$task.exit"
    date -u > "$session/results/$task.end"
  done
  [[ ! -e "$session/STOP" ]] || break
  sleep 2
done
date -u
