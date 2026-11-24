#!/bin/bash
#SBATCH --job-name=stageweave_a5_verify
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=8G
#SBATCH --gres=dcu:1
#SBATCH --time=00:15:00
#SBATCH --output=a5_verify_%j.out
#SBATCH --error=a5_verify_%j.err
set -euo pipefail
export P3_ROOT=/public/home/scnethpc26111/stageweave_p3a5
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
export P3_RUN=/public/home/scnethpc26111/stageweave_p3a5/run_1162830
export P2_ROOT=/public/home/scnethpc26111/stageweave_p2
source "$P2_ROOT/scripts/cpu_env.sh"
export PYTHONPATH="$P3_ROOT:$P2_ROOT/scripts:$PYTHONPATH"
/usr/local/python3.12/bin/python3 "$P3_ROOT/scripts/verify.py" "$P3_RUN" > "$P3_RUN/verify_a5_cpu.log" 2>&1
echo 0 > "$P3_RUN/verify_a5.exit"
