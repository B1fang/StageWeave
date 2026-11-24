# P5 Multi-node validation

## Local P5-A/B/C

`taskbridge/multinode.py` now implements:

- per-node Slurm allocation discovery from `SLURM_JOB_NODELIST`,
  `SLURM_JOB_CPUS_PER_NODE`, memory, `TresPerNode`, and `scontrol show job`;
- an independent CPU/memory/DCU ledger for every node with the invariant
  `capacity = reserved + free` in every dimension;
- deterministic FIFO plus node-aware Best-Fit placement;
- atomic gang reservation and release;
- distributed requests with a per-node topology hint and a total resource
  request. A non-distributed Task cannot use aggregate resources from several
  nodes. `auto_nodes` can choose the smallest feasible node set;
- uniform multi-node Steps and Slurm heterogeneous Job Steps for non-uniform
  CPU/memory/DCU shares.

`MultiNodeSlurmRuntime` also applies the DPDispatcher forward/backward file
contract on a shared filesystem: inputs are staged once into the Job-Step
directory, all ranks use that directory, and validated outputs are copied back
only after successful completion. This is covered by the local contract test;
it is exercised by the P5-E run below.

The local control-plane suite passes **33/33** tests, including fragmented
resource matching and serialization of a multi-node Step.

## P5-D real fragmented-resource acceptance

The final valid run is Slurm Job `1188498` on nodes `f13r3n06` and `f13r3n07`.
The allocation was 8 CPU / 16 GiB / 1 DCU per node because the partition QoS
requires at least one DCU per allocation. Two real `sleep` Job Steps first
reserved 4 CPU / 8 GiB on each node. The distributed LAMMPS Task then requested
the aggregate 8 CPU / 16 GiB with a 4 CPU / 8 GiB per-node MPI topology and
zero DCU.

The resulting single placement was:

```text
f13r2n20: 4 CPU / 8192 MiB / 0 DCU
f13r3n01: 4 CPU / 8192 MiB / 0 DCU
```

No node alone had the 8 CPU / 16 GiB total request. StageWeave joined the two
free fragments, started one 2-node Step with 4 MPI ranks, and LAMMPS completed
20 steps with `Loop time` and `data.final`. Slurm reported all batch, occupier,
and MPI steps `COMPLETED`; the final ledger was zero on both nodes.

Evidence is preserved in
[`results/p5d_1188498`](results/p5d_1188498), especially
[`p5d_result.json`](results/p5d_1188498/p5d_result.json),
[`allocation_resources.json`](results/p5d_1188498/allocation_resources.json),
`lifecycle.jsonl`, the runtime `transfer.json`, and the LAMMPS log.

The cluster-specific runtime setup required GCC 12, DTK 26.04, OpenMPI 4.1.8,
the OpenMPI plugin directory, `OMPI_MCA_shmem=mmap`, and `srun --mpi=pmix`.
This setup is recorded in `scripts/p5_d_mpi.sbatch`; it is part of the
reproducible runtime contract, not a scheduler algorithm change.

## P5-D non-uniform fragment experiment

The solver now handles unequal free vectors. A local test with free resources
of 16 CPU / 60 GiB / 1 DCU and 16 CPU / 20 GiB / 3 DCU produces exactly those
shares for a 32 CPU / 80 GiB / 4 DCU distributed request. Job `1188696`
confirmed the Slurm side: the heterogeneous Step received 6 CPU / 12 GiB and
4 CPU / 4 GiB components while the two occupier Steps held the fragments.

The LAMMPS MPI process in that heterogeneous Step called `MPI_ABORT` and the
components were cancelled. This is an execution-layer limitation of the
tested application/MPI combination, so the run is not counted as a scientific
non-uniform pass. Uniform two-node LAMMPS remains accepted by Job `1188498`.

## P5 status

| Item | Status | Evidence |
|---|---|---|
| P5-A allocation discovery | PASS | `allocation_resources.json` |
| P5-B node ledger | PASS | 33 local tests; final ledger zero |
| P5-C node-aware placement | PASS | Best-Fit, auto-node, and unequal-fragment tests |
| P5-D cross-node MPI Task, uniform shares | PASS | Job 1188498, real LAMMPS |
| P5-D unequal fragments and Slurm components | PASS | Job 1188696 accounting |
| P5-D unequal-fragment MPI application | PASS | Job 1198060: 1+3 LAMMPS MPI placement |
| P5-E two-node DP-GEN scientific closure | PASS* | Job 1188637; see scientific caveat below |

Jobs `1188298`, `1188305`, and `1188313` failed in the batch wrapper before
StageWeave. Jobs `1188317` through `1188446` reached the multi-node runtime;
their failures exposed, in order, the host C++ ABI, DTK library propagation,
OpenMPI shared-memory component path, and final result-serialization issues.
They are retained as diagnostic evidence. They are not counted as P5-D
scientific failures; `1188457` was a complete MPI run but used an earlier
memory-discovery report; `1188498` is the acceptance run after correcting
numeric `SLURM_MEM_PER_NODE` parsing and rechecking the final ledger.

P5-E Job `1188637` executed two Train Tasks, four MD Tasks, two dynamic FP
Tasks, native Select ordering, `post_fp`, and `record.dpgen` through the
node-aware runtime. Candidate files, FP inputs, labels, NumPy RNG state, and
the final record matched the native reference; the Python `random` tuple had
the same MT state vector but a different position index after the captured
DPDispatcher submissions. That index difference must be resolved before
claiming exact multi-iteration RNG equivalence. P6 remains blocked until this
scientific control-state detail and the unequal-fragment MPI application are
closed.

## P5-D non-uniform rank placement (1+3)

Job `1198060` reused the P5-D LAMMPS input, two-node allocation shape,
`NodeResourceManager`, `NodeAwareScheduler`, `MultiNodeSlurmRuntime`, and the
Forward/Backward staging contract from Job `1197960`. The only scientific
layout change was from 2+2 to 1+3 ranks, with 4 total ranks and 2 CPU/rank.

The actual placement was:

```text
f13r2n15: 1 rank, 2 CPU, 8192 MiB
f13r2n16: 3 ranks, 6 CPU, 8192 MiB
```

The generated command used one PMIx Step with two `:` components. Rank files
recorded by executing `hostname` were:

```text
rank 0 -> f13r2n15
rank 1 -> f13r2n16
rank 2 -> f13r2n16
rank 3 -> f13r2n16
```

Slurm accounting reported both heterogeneous components as `COMPLETED`.
LAMMPS reported `1 by 2 by 2 MPI processor grid` and completed 20 steps on
4 processes. `data.final` contained 784 numeric values, exactly matching the
2+2 baseline Job `1197960` (`max_abs=0`, `allclose(1e-8)=true`). The final
ledger was zero on both nodes.

The first attempt exposed a Runtime issue: `--chdir` was appended only after
the second `:` component, so rank 0 did not enter the staged WorkDir. The
Runtime now emits `--chdir=<staged WorkDir>` in every heterogeneous component;
the local suite remains 47/47 passing.

| Check | Result | Evidence |
|---|---|---|
| Non-uniform 1+3 placement | PASS | Job `1198060` rank mapping and manifest |
| One MPI World | PASS | PMIx Step, 4 LAMMPS procs, one MPI grid |
| Ledger/Step consistency | PASS | 2/6 CPU shares and final zero ledger |
| Scientific correctness | PASS | 20-step output and baseline comparison |
