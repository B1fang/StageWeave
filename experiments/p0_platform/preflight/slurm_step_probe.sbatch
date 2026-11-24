#!/bin/bash
#SBATCH --job-name=sw_p0_probe
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks=2
#SBATCH --cpus-per-task=2
#SBATCH --gres=dcu:1
#SBATCH --mem=8G
#SBATCH --time=00:04:00
#SBATCH --output=slurm_%j.out
#SBATCH --error=slurm_%j.err
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir "job_$SLURM_JOB_ID"
cd "job_$SLURM_JOB_ID"
date -u
hostname
scontrol show job "$SLURM_JOB_ID" > allocation.txt
module load compiler/dtk/26.04 compiler/gcc/12.2.0 mpi/openmpi/4.1.8/gcc-12.2.0/shca
export HWLOC_COMPONENTS=-opencl,-rsmi OMP_NUM_THREADS=1
export OMPI_MCA_mca_base_component_path="$MPI_HOME/lib/openmpi:/public/software/mpi/pmix/4.2.9/lib/pmix"
module -t list 2> modules.txt
srun --exclusive --exact --nodes=1 --ntasks=1 --cpus-per-task=2 --mem=2G --gres=none --cpu-bind=cores python3 ../cpu_task.py A A.json > A.log 2>&1 &
pa=$!
srun --exclusive --exact --nodes=1 --ntasks=1 --cpus-per-task=2 --mem=2G --gres=none --cpu-bind=cores python3 ../cpu_task.py B B.json > B.log 2>&1 &
pb=$!
ra=0; rb=0
wait "$pa" || ra=$?
wait "$pb" || rb=$?
printf 'A=%s B=%s\n' "$ra" "$rb" > cpu_exitcodes.txt
cpu_check=0
python3 - <<'PY' > cpu_verdict.json || cpu_check=$?
import json
from pathlib import Path
a,b=[json.loads(Path(n+'.json').read_text()) for n in ('A','B')]
overlap=min(a['end_ns'],b['end_ns'])-max(a['start_ns'],b['start_ns'])
disjoint=set(a['affinity']).isdisjoint(b['affinity'])
same=a['host']==b['host'] and a['slurm']['SLURM_JOB_ID']==b['slurm']['SLURM_JOB_ID']
ok=overlap>0 and disjoint and same and len(a['affinity'])==len(b['affinity'])==2
print(json.dumps(dict(pass_cpu=ok,overlap_seconds=overlap/1e9,disjoint=disjoint,same_host_allocation=same),indent=2))
raise SystemExit(0 if ok else 1)
PY
# Device and application checks execute inside an explicitly allocated step.
srun --exclusive --exact -N1 -n1 -c2 --mem=4G --gres=dcu:1 --cpu-bind=cores bash -c '
  set +e
  hostname; uname -a
  env | sort | grep -E "^(SLURM|HIP_VISIBLE|ROCR_VISIBLE|CUDA_VISIBLE)"
  timeout 20 rocm-smi; echo "rocm_smi_exit=$?"
  timeout 30 /public/home/scnethpc26111/lammps-bw-20261015/build/lmp -h > lmp_help.txt 2>&1
  echo "lmp_help_exit=$?"
  timeout 60 hipcc --offload-arch=gfx936 ../hip_smoke.cpp -o hip_smoke > hip_build.log 2>&1
  build=$?; echo "hip_build_exit=$build"
  if [ "$build" = 0 ]; then timeout 20 ./hip_smoke; echo "hip_run_exit=$?"; fi
  for x in dp dpgen abacus vasp_std pw.x; do command -v "$x" || true; done
' > compute_inventory.txt 2>&1
date -u
exit "$cpu_check"
