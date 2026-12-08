#!/bin/bash
# P6-0: build a host (non-container) MPI ABACUS 3.9.0, plane-wave only, with
# the GCC 12.2 + OpenMPI 4.1.8 (PMIx) stack already validated by P5-D for
# cross-node Job Steps, then check it numerically on one node.
#SBATCH --job-name=p6_abacus_build
#SBATCH --partition=hx1hdnormal01
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=64G
# Partition QoS allows at most 16 CPUs per DCU; the DCUs are not used.
#SBATCH --gres=dcu:2
#SBATCH --time=01:30:00
#SBATCH --output=p6_build_%j.out
#SBATCH --error=p6_build_%j.err
set -euo pipefail
P6="$SLURM_SUBMIT_DIR"
OUT="$P6/abacus_mpi"
SRC_TGZ=/public/home/scnethpc26111/stageweave-p0-20261116/abacus-v3.9.0.tar.gz
module purge >/dev/null 2>&1 || true
module load compiler/gcc/12.2.0 mpi/openmpi/4.1.8/gcc-12.2.0/shca compiler/cmake/3.24.1 \
            mathlib/fftw/3.3.8-gcc-7.3.1-double mathlib/openblas/0.3.7 mathlib/scalapack/2.0.2
FFTW_D=/public/software/mathlib/fftw/3.3.8/double/gnu
FFTW_S=/public/software/mathlib/fftw/3.3.8/single/gnu
OPENBLAS=/public/software/mathlib/OpenBLAS-0.3.7
SCALAPACK=/public/software/mathlib/scalapack-2.0.2
MPI_LIB=/public/software/mpi/openmpi/openmpi-4.1.8/lib
mkdir -p "$OUT"
if [[ ! -d "$OUT/src" ]]; then
  mkdir -p "$OUT/src.tmp"; tar -xzf "$SRC_TGZ" -C "$OUT/src.tmp" --strip-components=1; mv "$OUT/src.tmp" "$OUT/src"
fi
sha256sum "$SRC_TGZ" > "$OUT/source.sha256"
cmake -S "$OUT/src" -B "$OUT/build" \
  -D CMAKE_BUILD_TYPE=Release -D CMAKE_CXX_COMPILER=mpicxx -D CMAKE_C_COMPILER=mpicc \
  -D ENABLE_LCAO=OFF -D ENABLE_MPI=ON -D USE_OPENMP=OFF -D USE_ELPA=OFF \
  -D ENABLE_LIBXC=OFF -D BUILD_TESTING=OFF -D COMMIT_INFO=OFF \
  -D FFTW3_DIR="$FFTW_D" -D FFTW3_FLOAT_LIBRARY="$FFTW_S/lib/libfftw3f.so" \
  -D BLA_VENDOR=OpenBLAS -D CMAKE_PREFIX_PATH="$OPENBLAS" \
  -D BLAS_LIBRARY="$OPENBLAS/lib/libopenblas.so" -D LAPACK_LIBRARIES="$OPENBLAS/lib/libopenblas.so" \
  -D SCALAPACK_DIR="$SCALAPACK/lib" > "$OUT/cmake.log" 2>&1
cmake --build "$OUT/build" -j32 > "$OUT/build.log" 2>&1
BIN="$OUT/build/abacus_pw"
[[ -x "$BIN" ]]
mkdir -p "$OUT/bin"; cp "$BIN" "$OUT/bin/abacus_pw"
# Self-contained launch environment.  OpenMPI 4.1.8 must precede the
# ScaLAPACK module's HPC-X libmpi.so.40 so a single MPI library is loaded.
cat > "$OUT/bin/abacus_mpi.sh" <<ENV
#!/bin/bash
export LD_LIBRARY_PATH="$MPI_LIB:$LD_LIBRARY_PATH"
export OMPI_MCA_orte_tmpdir_base="/tmp/sw_p6_ompi_\${SLURM_JOB_ID:-x}"
export OMPI_MCA_opal_tmpdir_base="\$OMPI_MCA_orte_tmpdir_base"
# UCX PML hangs in MPI_Finalize (del_procs) across nodes (job 1376216); use ob1.
export OMPI_MCA_pml=ob1
export OMPI_MCA_btl=self,tcp
# Nodes also carry docker0/flannel/ib addresses that are not routable between
# nodes; letting TCP pick them hangs cross-node Steps (job 1376026).
export OMPI_MCA_btl_tcp_if_include=10.0.0.0/8
export OMPI_MCA_oob_tcp_if_include=10.0.0.0/8
export OMPI_MCA_shmem=mmap
export OMPI_MCA_mca_base_component_path="/public/software/mpi/openmpi/openmpi-4.1.8/lib/openmpi"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
exec "$OUT/bin/abacus_pw" "\$@"
ENV
chmod +x "$OUT/bin/abacus_mpi.sh"
ldd "$OUT/bin/abacus_pw" > "$OUT/bin/abacus_pw.ldd"
sha256sum "$OUT/bin/abacus_pw" > "$OUT/bin/abacus_pw.sha256"
# Numerical check (one node): data16 frame 0, P2 FP parameters.
export PYTHONPATH=/public/home/scnethpc26111/stageweave_p5/provisioning/site
/usr/local/python3.12/bin/python3 "$P6/scripts/abacus_check.py" "$OUT" 1 4 16
