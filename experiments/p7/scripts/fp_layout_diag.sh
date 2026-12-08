#!/bin/bash
# Why does an 8-rank ABACUS SCF run ~1.6x faster split 4+4 over two nodes than
# on one node (P7 calibration, job 1376807)?  Factorial runs on Si54 that
# separate competing explanations:
#   H-a NUMA / memory bandwidth   H-b SMT (CPUs = hardware threads)
#   H-c intra-node MPI over TCP   H-d co-tenant interference   H-e frequency
# Every rank records host, allowed CPUs and NUMA binding before exec.
# Usage (inside an allocation): fp_layout_diag.sh OUT CASE_TEMPLATE_DIR
set -uo pipefail
OUT=$1; TEMPLATE=$2; REPS=${REPS:-2}
ABACUS="$P6_ROOT/abacus_mpi/bin/abacus_mpi.sh"
mkdir -p "$OUT"
# Topology and scheduler view of the allocated nodes.
for n in $(scontrol show hostnames "$SLURM_JOB_NODELIST"); do
  srun -N1 -n1 -w "$n" --exact --gres=none -c1 --mem=1G bash -c \
    'echo "== $(hostname)"; lscpu | grep -E "^(CPU\(s\)|Thread|Core|Socket|NUMA|Model name|CPU MHz|L3)"; numactl -H 2>/dev/null | head -12; grep Cpus_allowed_list /proc/self/status' \
    >> "$OUT/topology.txt" 2>&1
  scontrol show node "$n" | grep -E "CPUTot|ThreadsPerCore|CoresPerSocket|Sockets|CPUAlloc|AllocTRES" >> "$OUT/topology.txt"
done
# Variant wrappers: identical except the MPI byte-transfer layer.
cp "$ABACUS" "$OUT/abacus_tcp.sh"
sed 's|^export OMPI_MCA_btl=self,tcp$|export OMPI_MCA_btl=self,vader,tcp|' "$ABACUS" > "$OUT/abacus_vader.sh"
# Per-rank probe, then exec the wrapper.
cat > "$OUT/probe.sh" <<'EOF'
#!/bin/bash
w=$1; shift
echo "rank=$SLURM_PROCID host=$(hostname) $(grep Cpus_allowed_list /proc/self/status | tr -d '\t') $(numactl --show 2>/dev/null | grep -E '^(nodebind|membind)' | tr '\n' ' ')" >> probe.txt
exec bash "$w" "$@"
EOF
chmod +x "$OUT/probe.sh"
run() {  # label wrapper srun-args...
  local label=$1 wrapper=$2; shift 2
  for rep in $(seq 1 "$REPS"); do
    local case="$OUT/$label.r$rep"; rm -rf "$case"; mkdir -p "$case"
    cp "$TEMPLATE"/{INPUT,KPT,STRU,Si.upf} "$case/"
    local tenants; tenants=$(for n in $(scontrol show hostnames "$SLURM_JOB_NODELIST"); do
      echo "$n:$(squeue -w "$n" -h -o %i | wc -l)"; done | tr '\n' ' ')
    local t0; t0=$(date +%s.%N)
    (cd "$case" && timeout 600 srun --exclusive --exact -n 8 -c 1 --mem-per-cpu=2G --gres=none --mpi=pmix \
        --cpu-bind=verbose,"${BIND:-cores}" "$@" bash "$OUT/probe.sh" "$wrapper" > stdout.log 2> srun.err)
    local rc=$?
    local wall; wall=$(echo "$(date +%s.%N) - $t0" | bc)
    local e; e=$(grep -oE 'FINAL_ETOT_IS\s+-?[0-9.]+' "$case/OUT.ABACUS/running_scf.log" 2>/dev/null | awk '{print $2}')
    echo "{\"label\":\"$label\",\"rep\":$rep,\"rc\":$rc,\"wall_s\":$wall,\"energy_ev\":\"$e\",\"tenants\":\"$tenants\"}" >> "$OUT/runs.jsonl"
  done
}
# 1 baseline: one node, compact core binding (what the workflow does)
BIND=cores   run single_cores   "$OUT/abacus_tcp.sh"   -N1
# 2 one node, no binding (kernel spreads ranks)
BIND=none    run single_nobind  "$OUT/abacus_tcp.sh"   -N1
# 3 one node, one rank per physical core (H-b)
BIND=cores   run single_nosmt   "$OUT/abacus_tcp.sh"   -N1 --hint=nomultithread
# 4 one node, ranks cycled over sockets (H-a)
BIND=cores   run single_cyclic  "$OUT/abacus_tcp.sh"   -N1 --distribution=block:cyclic
# 5 one node, shared-memory BTL (H-c)
BIND=cores   run single_vader   "$OUT/abacus_vader.sh" -N1
# 6 split 4+4 over two nodes, TCP and vader
BIND=cores   run split_tcp      "$OUT/abacus_tcp.sh"   -N2 --ntasks-per-node=4
BIND=cores   run split_vader    "$OUT/abacus_vader.sh" -N2 --ntasks-per-node=4
cat "$OUT/runs.jsonl"
