#!/bin/bash
set -euo pipefail
case_dir="$SW_ROOT/minimal_case"
mkdir -p "$case_dir/pseudo"
image=/public/software/apps/sag-tool/matsoft/abacus/abacus.sif
srun --mpi=none --exact -n1 -c2 --mem=4G --gres=none singularity exec --cleanenv "$image" cat /opt/pseudo/SG15_ONCV_v1.0_upf/Si_ONCV_PBE-1.0.upf > "$case_dir/pseudo/Si.upf"
sha256sum "$case_dir/pseudo/Si.upf"
for i in 0 1; do
  dir="$case_dir/seed_$i"
  mkdir -p "$dir"
  cat > "$dir/INPUT" <<EOF
INPUT_PARAMETERS
suffix SEED
calculation scf
basis_type pw
device cpu
ntype 1
ecutwfc 30
scf_thr 1e-6
scf_nmax 80
symmetry 0
cal_force 1
cal_stress 1
nbands 8
smearing_method gaussian
smearing_sigma 0.01
pseudo_dir $case_dir/pseudo
EOF
  cat > "$dir/KPT" <<'EOF'
K_POINTS
0
Gamma
1 1 1 0 0 0
EOF
  coord=1.3775
  [[ "$i" != 1 ]] || coord=1.3375
  cat > "$dir/STRU" <<EOF
ATOMIC_SPECIES
Si 28.0855 Si.upf

LATTICE_CONSTANT
1.8897261246257702

LATTICE_VECTORS
0 2.715 2.715
2.715 0 2.715
2.715 2.715 0

ATOMIC_POSITIONS
Cartesian
Si
0.0
2
0 0 0 0 0 0
$coord 1.3575 1.3575 0 0 0
EOF
  (cd "$dir"; timeout 100 srun --mpi=none --exact -n1 -c2 --mem=4G --gres=none --cpu-bind=cores singularity exec --cleanenv --env OMP_NUM_THREADS=2,OPENBLAS_NUM_THREADS=1,MKL_NUM_THREADS=1 "$image" abacus > abacus.stdout 2> abacus.stderr)
  grep -E 'final etot|convergence|TOTAL-FORCE|total energy' "$dir/OUT.SEED/running_scf.log" | tail -12
done
