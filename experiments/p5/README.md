# StageWeave P5：Multi-node Runtime

P5 extends the fixed-allocation runtime from one global resource pool to a
node-aware pool. `taskbridge/multinode.py` contains the implementation:

- `AllocationResources` discovers the allocation node list and per-node CPU,
  memory and DCU reservation from Slurm. Discovery fails when a per-node
  quantity is unavailable instead of substituting physical node capacity.
- `NodeResourceManager` maintains `capacity = reserved + free` independently
  for every node and reserves a multi-node Task atomically as a gang.
- A distributed Task may provide both a per-node topology hint and a total
  CPU/memory/DCU request. The placement search can join fragmented free
  portions across nodes; a non-distributed Task can never use this path, and
  explicit total resources are rejected unless `distributed=True`.
- A distributed Task can set `auto_nodes=True` and leave the per-node split
  open. The solver computes unequal shares from live free vectors. MPI
  placements with unequal shares use Slurm heterogeneous Job Step components;
  the application/MPI stack still has to support that topology.
- `NodeAwareScheduler` keeps FIFO ready order and adds deterministic
  node-aware best-fit placement. It does not modify DP-GEN dependency or Joint
  priority logic.
- `MultiNodeSlurmRuntime` launches one `srun --exclusive --exact` Job Step for
  a placement. A multi-node Task is one Step with `--nodes`,
  `--ntasks-per-node` and `--mpi=pmix`, not several independent Tasks.

## Local validation

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -q
```

The P5 tests use synthetic Slurm records for discovery and fake processes for
the scheduler. They do not claim that an MPI binary works on the cluster.

## P5-D real acceptance

`scripts/p5_d_mpi.sbatch` requests two nodes with two MPI ranks per node and
runs a small real LAMMPS MPI calculation through `MultiNodeSlurmRuntime`.
The partition QoS currently requires at least one DCU per allocation, so the
allocation requests one DCU per node while the CPU-only MPI Job Step requests
`--gres=none`; the per-node ledger records these separately.
It records the allocation discovery, Task placement, Slurm command, lifecycle,
and output validation. Submit only after the test-only check:

```bash
sbatch --test-only scripts/p5_d_mpi.sbatch
sbatch scripts/p5_d_mpi.sbatch
```

The script first launches two real `sleep` Steps that occupy half of each
node. The LAMMPS Task requests 8 CPU / 16 GiB in total, with a 4 CPU / 8 GiB
per-node MPI topology, so neither node alone can satisfy the total request.
StageWeave must join the two free fragments, launch one Step on both nodes,
and release all three Steps. A successful run must show two distinct nodes in
one `srun` Step, `Loop time` in the LAMMPS log, a written `data.final`, and a
zeroed node ledger after completion.

P5-E and P6 are intentionally not started by this script. They require the
real DP-GEN adapter and scientific inputs to be frozen after P5-D passes.

The current acceptance status and raw Job 1188498 evidence are in
[`P5_MULTINODE_VALIDATION.md`](P5_MULTINODE_VALIDATION.md).
