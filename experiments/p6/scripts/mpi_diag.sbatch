#!/bin/bash
# Cross-node MPI ABACUS reliability diagnosis (jobs 1376026/1376216/1376304):
#   A  ob1 PML over 10.x TCP           (UCX avoided; one 2 s startup failure seen)
#   B  UCX PML restricted to one IB HCA port and rc/sm/self transports
# Each variant runs the Si16 SCF with 8 ranks over 2 nodes REPS times, every
# run bounded and its log kept.
#SBATCH --job-name=p6_mpi_diag
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=30G
#SBATCH --gres=dcu:1
#SBATCH --time=01:00:00
#SBATCH --output=p6_diag_%j.out
#SBATCH --error=p6_diag_%j.err
set -uo pipefail
ROOT="$SLURM_SUBMIT_DIR"
OUT="$ROOT/results/mpi_diag_${SLURM_JOB_ID}"; mkdir -p "$OUT"; ln -s "$ROOT/abacus_mpi/bin" "$OUT/bin"
# cpu_env.sh enables set -u and reads SW_ROOT: export it first (job 1376331
# died silently in 1 s when it was sourced before SW_ROOT existed).
export SW_ROOT=/public/home/scnethpc26111/stageweave-p0-20261116
source /public/home/scnethpc26111/stageweave_p2/scripts/cpu_env.sh
set +e
export PYTHONPATH="$ROOT/provisioning/site:${PYTHONPATH:-}"
PY=/usr/local/python3.12/bin/python3
REPS="${REPS:-15}"
for n in $(scontrol show hostnames "$SLURM_JOB_NODELIST"); do
  srun -N1 -n1 -w "$n" --exact --gres=none -c1 --mem=1G bash -c \
    'echo "== $(hostname)"; ibv_devinfo 2>/dev/null | grep -E "hca_id|port:|state|link_layer"; ls /sys/class/infiniband 2>/dev/null' \
    >> "$OUT/ib_devices.txt" 2>&1
done
BASE="$ROOT/abacus_mpi/bin/abacus_mpi.sh"
HCA=$(ls /sys/class/infiniband 2>/dev/null | head -1)
# Variant B: same wrapper, UCX PML restricted to one HCA port.
sed -e 's|^export OMPI_MCA_pml=ob1$|export OMPI_MCA_pml=ucx|' \
    -e "s|^export OMPI_MCA_btl=self,tcp\$|export OMPI_MCA_btl=^openib\nexport UCX_NET_DEVICES=${HCA}:1\nexport UCX_TLS=rc,sm,self|" \
    "$BASE" > "$OUT/abacus_ucx_ib.sh"
cp "$BASE" "$OUT/abacus_ob1_tcp.sh"
for variant in ob1_tcp ucx_ib; do
  for rep in $(seq 1 "$REPS"); do
    t0=$(date +%s.%N)
    P6_CHECK_NODES=2 P6_CHECK_TAG="_${variant}_$rep" P6_ABACUS_WRAPPER="$OUT/abacus_$variant.sh" \
      timeout 120 $PY "$ROOT/scripts/abacus_check.py" "$OUT" 8 > "$OUT/${variant}_$rep.log" 2>&1
    rc=$?
    echo "$variant $rep rc=$rc wall=$(echo "$(date +%s.%N) - $t0" | bc)" >> "$OUT/summary.txt"
  done
done
sacct -j "$SLURM_JOB_ID" --format=JobID,State,ExitCode,Elapsed,NodeList -P > "$OUT/accounting.txt"
cat "$OUT/summary.txt"
