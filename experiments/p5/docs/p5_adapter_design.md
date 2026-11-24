# StageWeaver P5 Adapter Design

## Boundary

The DP-GEN Adapter owns command interpretation, Task-level resource
normalization, validation, file/work-directory preservation and placement
constraints.  The Scheduler consumes normalized fields and never parses
scientific command strings.  The Runtime emits one Slurm Job Step according to a
validated placement and executes the original payload without changing its
scientific arguments.

## Normalized execution states

Each captured Task gets `contract.execution`:

- `status=resolved`: a supported simple `srun`, `mpirun/mpiexec`, or `torchrun`
  form supplied explicit rank and CPU-per-rank information.
- `status=original_only`: direct commands or shell/composite wrappers are kept
  byte-for-byte and may run only with the original launcher/path; no automatic
  rank remapping is allowed.
- `status=reject`: a launcher was detected but required rank/topology information
  was missing or contradicted the stage budget.

The normalized TaskSpec fields (`nodes`, `ranks_per_node`, `cpus_per_rank`,
`total_ranks`, `launcher`, `distributed`) are populated only for `resolved`
tasks.  Compatibility defaults remain in the dataclass for old callers, but
`placement_policy` and `resource_status` prevent those defaults from being used
as evidence.

## Supported command forms

The first implementation intentionally accepts only simple, shell-free forms:

- `srun` with explicit `--nodes/-N`, `--ntasks/-n` or
  `--ntasks-per-node`, and `--cpus-per-task/-c`.
- `mpirun`/`mpiexec` with explicit `-np/-n` and either `-npernode` or a
  resolvable node count.
- `torchrun` with explicit `--nproc-per-node` and `--nnodes`.

A command containing shell sequencing, `bash -c`, arbitrary wrapper scripts,
restart branches or multiple scientific phases is `original_only`.  The complete
original command, workdir and file lists remain in the TaskSpec contract.

DCU-per-rank is considered resolved only when explicitly expressed as
`--gpus-per-task`/`--gpus-per-rank`, or when an Adapter rule explicitly declares
that the launcher allocation is one device per rank.  A stage-level
`gpu_per_node`/`gpu_per_node` value alone is not sufficient.

## Resource validation

Stage/Submission resources are retained as an allocation budget.  Resolved
Task topology must fit the declared budget when both are comparable:

```text
nodes <= number_node
ranks_per_node * cpus_per_rank <= cpu_per_node
explicit DCU demand <= gpu_per_node (or custom DCU budget)
```

Memory remains scoped as `memory_per_node_mib` when the stage config supplies
`memory_size` or `memory_per_node_mib`; it is not converted into a per-rank
value.  `group_size` and `para_deg` remain Job controls.

## Composite commands

Train/restart/freeze/export commands are preserved as one atomic payload.  The
Adapter does not split them unless every phase has an independently validated
contract.  A composite command is therefore `original_only` and cannot be
silently transformed into an MPI or distributed task.

## Runtime contract

For `resolved` tasks, the Runtime can generate an explicit Job Step from the
normalized topology.  For `original_only` tasks it must preserve the command and
must not invent a rank mapping.  If the selected scheduler would require a
remap, admission is rejected with the parser reason.  File staging, backward
collection, restart files, environment/container entrypoints and output
validation stay in the existing contract.
