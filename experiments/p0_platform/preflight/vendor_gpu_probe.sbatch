#!/bin/bash
#SBATCH --job-name=sw_deepmd_dcu
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --gres=dcu:1
#SBATCH --mem=12G
#SBATCH --time=00:10:00
#SBATCH --output=slurm_%j.out
#SBATCH --error=slurm_%j.err
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
root="$PWD"
run="$root/vendor_job_$SLURM_JOB_ID"
mkdir "$run"
cd "$run"
cp "$root/vendor_env.sh" runtime_env.used.sh
cp "$root/vendor_torch_smoke.py" torch_smoke.used.py
cp "$root/vendor_deepmd_verify.py" deepmd_verify.used.py
cp "$root/vendor_gpu_probe.sbatch" batch_script.used.sh
sha256sum ./*.used.* > sources.sha256
scontrol show job "$SLURM_JOB_ID" > allocation.txt
module load singularity/3.7.3 compiler/dtk/26.04
srun --exact --mpi=none -n1 -c1 --mem=1G --gres=dcu:1 python3 "$root/device_visibility.py" > native_device.json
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
mkdir -p "$stage/hylog"
srun --exclusive --exact --mpi=none -n1 -c4 --mem=10G --gres=dcu:1 --cpu-bind=cores bash -c '
  # Forward only the device masks actually assigned to this Slurm Step.
  for key in HIP_VISIBLE_DEVICES ROCR_VISIBLE_DEVICES CUDA_VISIBLE_DEVICES; do
    if [[ -v "$key" ]]; then export "SINGULARITYENV_${key}=${!key}"; fi
  done
  exec "$@"
' _ singularity exec --cleanenv --bind "/opt/hyhal:/opt/hyhal:ro,$stage/hylog:/var/log/hylog" --env "SW_VENDOR_PY=$SW_VENDOR_PY,SW_CASE=$SW_CASE" "$image" bash -c '
  set -euo pipefail
  source runtime_env.used.sh
  ls -l /dev/kfd /dev/mkfd /dev/dri
  cat /proc/self/cgroup
  python3 torch_smoke.used.py > torch_smoke.json
  python3 -m deepmd --pt train input.json > train.log 2>&1
  python3 -m deepmd --pt freeze -o frozen_model.pth > freeze.log 2>&1
  python3 deepmd_verify.used.py > inference.log 2>&1
' > container.log 2>&1
date -u
