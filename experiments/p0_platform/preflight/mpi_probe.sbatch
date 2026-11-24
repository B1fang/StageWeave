#!/bin/bash
#SBATCH --job-name=sw_p0_mpi
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=2
#SBATCH --cpus-per-task=2
#SBATCH --gres=dcu:1
#SBATCH --mem=8G
#SBATCH --time=00:03:00
#SBATCH --output=slurm_%j.out
#SBATCH --error=slurm_%j.err
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir "job_$SLURM_JOB_ID"
cd "job_$SLURM_JOB_ID"
scontrol show job "$SLURM_JOB_ID" > allocation.txt
module load compiler/dtk/26.04 compiler/gcc/12.2.0 mpi/openmpi/4.1.8/gcc-12.2.0/shca
export HWLOC_COMPONENTS=-opencl,-rsmi OMP_NUM_THREADS=1
export OMPI_MCA_mca_base_component_path="$MPI_HOME/lib/openmpi:/public/software/mpi/pmix/4.2.9/lib/pmix"
mpicc ../mpi_smoke.c -o mpi_smoke > mpi_build.log 2>&1
set +e
timeout 40 srun --mpi=pmix --exclusive --exact -N1 -n2 -c1 --mem=2G --gres=none --cpu-bind=cores ./mpi_smoke > mpi_pmix.txt 2>&1
echo "mpi_pmix_exit=$?" > exitcodes.txt
timeout 40 srun --mpi=pmix --exclusive --exact -N1 -n1 -c2 --mem=4G --gres=dcu:1 --cpu-bind=cores /public/home/scnethpc26111/lammps-bw-20261015/build/lmp -h > lmp_pmix_help.txt 2>&1
echo "lmp_pmix_help_exit=$?" >> exitcodes.txt
date -u
