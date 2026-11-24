#!/bin/bash
#SBATCH --job-name=sw_deepmd_dcu
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --gres=dcu:1
#SBATCH --mem=12G
#SBATCH --time=00:20:00
#SBATCH --output=slurm_%j.out
#SBATCH --error=slurm_%j.err
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
root="$PWD"
run="$root/vendor_job_$SLURM_JOB_ID"
mkdir "$run"
cd "$run"
scontrol show job "$SLURM_JOB_ID" > allocation.txt
module load singularity/3.7.3
stage="/tmp/sw_vendor_$SLURM_JOB_ID"
mkdir -p "$stage/python" "$stage/cache"
tar -xzf "$root/vendor_python.tar.gz" -C "$stage/python"
export SW_ROOT="$root" SW_CASE="$root/minimal_case"
export SW_VENDOR_PY="$stage/python"
python3 - <<'PY'
import json,os
from pathlib import Path
root=Path(os.environ['SW_ROOT'])
p=json.loads((root/'minimal_case/training_template.json').read_text())
p['training']['training_data']['systems']=[str(root/'minimal_case/initial')]
Path('input.json').write_text(json.dumps(p,indent=2))
PY
image="$stage/vendor_hygon.sqsh"
# Use node-local storage for the image and validate the staged bytes before use.
df -h "$stage" > staging_filesystem.txt
cp "$root/vendor_hygon.sqsh" "$image"
sha256sum -c - <<CHECK > image_integrity.txt
698266143980e559a242ba55661f9c9d5bd972b2279b83207e9af347a89024ad  $image
CHECK
srun --exclusive --exact --mpi=none -n1 -c4 --mem=10G --gres=dcu:1 --cpu-bind=cores singularity exec --cleanenv --bind /dev/kfd,/dev/dri --env "SW_VENDOR_PY=$SW_VENDOR_PY,SW_CASE=$SW_CASE" "$image" bash -c '
  set -euo pipefail
  source /public/home/scnethpc26111/stageweave-p0-20261116/vendor_env.sh
  python3 /public/home/scnethpc26111/stageweave-p0-20261116/vendor_torch_smoke.py > torch_smoke.json
  python3 -m deepmd --pt train input.json > train.log 2>&1
  python3 -m deepmd --pt freeze -o frozen_model.pth > freeze.log 2>&1
  python3 /public/home/scnethpc26111/stageweave-p0-20261116/vendor_deepmd_verify.py > inference.log 2>&1
' > container.log 2>&1
date -u
