#!/usr/bin/env bash
# Read-only login-node inventory. No computation, installations or job submission.
set -u
stamp=$(date -u +%Y%m%dT%H%M%SZ)
out=${1:-.}
mkdir -p "$out"
report="$out/${stamp}_environment.txt"
exec > >(tee "$report") 2>&1
section() { printf '\n### %s\n' "$*"; }
probe() { printf '\n$'; printf ' %q' "$@"; printf '\n'; timeout 25 "$@"; printf 'exit=%s\n' "$?"; }
section 'Scope: login inventory only; presence is not runtime verification'
probe date -u
probe hostname
probe uname -a
probe cat /etc/os-release
probe getconf GNU_LIBC_VERSION
probe lscpu
section 'Default shell environment'
for x in python python3 dpgen dpdisp dp lmp lmp_mpi mpirun mpicc vasp_std vasp abacus pw.x sbatch srun nvidia-smi rocm-smi rocminfo hipcc apptainer singularity; do
  command -v "$x" || printf 'NOT_ON_PATH %s\n' "$x"
done
probe python3 -V
probe python3 -c 'import importlib.metadata as m; import sys; print("executable",sys.executable); names=["dpgen","dpdispatcher","deepmd-kit","torch","tensorflow","numpy","mpi4py"]; [(print(n,m.version(n)) if m.packages_distributions() and any(d.metadata["Name"].lower()==n.lower() for d in m.distributions()) else print(n,"NOT_INSTALLED_IN_THIS_PYTHON")) for n in names]'
section 'Modules (available software, not loaded or verified)'
module -t list 2>&1
module -t avail 2>&1
section 'Slurm'
probe srun --version
probe sinfo -o '%P %a %l %D %c %G'
probe scontrol show partition
probe bash -c 'scontrol show config | grep -Ei "SelectType|TaskPlugin|ProctrackType|GresTypes|SlurmctldVersion|MpiDefault|LaunchParameters|SchedulerType"'
section 'Known existing application build'
probe ls -l /public/home/scnethpc26111/lammps-bw-20261015/build/lmp
probe bash -c 'ls /public/home/scnethpc26111/lammps-bw-20261015/build/CMakeCache.txt && grep -Ei "deepmd|CMAKE_INSTALL_PREFIX|MPI_CXX_COMPILER|CMAKE_CXX_COMPILER" /public/home/scnethpc26111/lammps-bw-20261015/build/CMakeCache.txt'
section 'Compute devices on login node only'
probe bash -c 'ls -l /dev/kfd /dev/dri /dev/nvidia* 2>/dev/null'
section 'Summary follows in separate file'
summary="$out/${stamp}_summary.txt"
cat > "$summary" <<EOF
DP-GEN on Sugon P0 — login-node inventory
UTC: $stamp
Host: $(hostname)
Evidence: $(basename "$report")
This inventory does not execute training, inference, DFT or compute-node probes.
Slurm/resource/application presence must not be interpreted as P0 PASS.
Python package absence applies only to the recorded interpreter.
Missing PATH entries do not prove cluster-wide absence; inspect module inventory.
CPU task isolation, concurrent steps, accelerator compatibility, training,
LAMMPS deepmd runtime and a working FP solver remain UNVERIFIED.
EOF
cat "$summary"
