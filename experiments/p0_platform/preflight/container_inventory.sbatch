#!/bin/bash
#SBATCH --job-name=sw_fp_inventory
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --gres=dcu:1
#SBATCH --mem=8G
#SBATCH --time=00:04:00
#SBATCH --output=slurm_%j.out
#SBATCH --error=slurm_%j.err
set -eu
cd "$SLURM_SUBMIT_DIR"
mkdir "job_$SLURM_JOB_ID"
cd "job_$SLURM_JOB_ID"
module load singularity/3.7.3
timeout 100 srun --exact -n1 -c4 --mem=4G --gres=none singularity exec --cleanenv /public/software/apps/sag-tool/matsoft/abacus/abacus.sif bash -c '
  echo "PATH=$PATH"; command -v abacus; command -v mpirun; command -v python3
  ls / /opt /usr/local /root
  find /opt /usr/local /root -maxdepth 4 \( -iname "*abacus*" -o -iname "*.upf" -o -iname "*pseudo*" -o -iname "*deepmd*" -o -iname "*torch*" \) 2>/dev/null | head -100
  abacus --version 2>&1 | head -20
' > abacus_container.txt 2>&1
