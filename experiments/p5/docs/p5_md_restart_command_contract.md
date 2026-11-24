# Controlled DP-GEN Model-Deviation Command Contract

This contract is based on the vendored DP-GEN 0.14.0 source and the captured
P5-E commands. It deliberately describes one supported user command shape; it
is not a generic shell parser.

## Source-grounded command generation

`run_model_devi()` dispatches to `run_md_model_devi()` at
`provisioning/site/dpgen/generator/run.py:3266-3269`. For the LAMMPS engine,
`run_md_model_devi()` reads the user-provided `mdata["model_devi_command"]`
at `run.py:3096-3102`, constructs the restart branch at `run.py:3133-3141`,
and passes the resulting command to `make_submission()` at `run.py:3247-3263`.

For `nbeads` absent, DP-GEN constructs exactly this logical command:

```text
{ if [ ! -f dpgen.restart.10000 ]; then
    <model_devi_command> -i input.lammps -v restart 0;
  else
    <model_devi_command> -i input.lammps -v restart 1;
  fi }
```

It then wraps it as:

```text
/bin/bash -c '<quoted logical command>'
```

DP-GEN does not add `srun`, `mpirun`, or `torchrun`. Those launchers must be
part of the user-provided `model_devi_command` if the application requires one.
DPDispatcher puts the resulting string in `Task.command`; its Slurm backend
only contributes the batch header and does not rewrite this command.

## Minimal normalized user configuration

The user-controlled part can be:

```json
{
  "model_devi": {
    "command": "srun -N2 -n4 -c2 --mpi=pmix singularity exec /apps/lammps.sif lmp",
    "resources": {
      "number_node": 2,
      "cpu_per_node": 8,
      "gpu_per_node": 0,
      "group_size": 1,
      "para_deg": 1
    }
  }
}
```

The actual machine configuration still needs the normal DPDispatcher Machine
fields. On a partition requiring a nonzero DCU QOS request, the allocation
must satisfy that platform policy separately; it does not change the CPU MPI
layout in this example.

For that input, the final `Task.command` is:

```text
/bin/bash -c '{ if [ ! -f dpgen.restart.10000 ]; then srun -N2 -n4 -c2 --mpi=pmix singularity exec /apps/lammps.sif lmp -i input.lammps -v restart 0; else srun -N2 -n4 -c2 --mpi=pmix singularity exec /apps/lammps.sif lmp -i input.lammps -v restart 1; fi }'
```

The exact outer quote representation can vary with Python `shlex.quote`, but
the branch and argument structure comes from the source above.

## Ownership of semantics

| Item | User controls | DP-GEN controls |
|---|---|---|
| Launcher and topology | `srun -N2 -n4 -c2 --mpi=pmix` | Nothing is inferred or added |
| Container and executable | `singularity exec ... lmp` | Nothing is changed |
| LAMMPS input and restart argument | Executable prefix and its options | Adds `-i input.lammps -v restart 0/1` |
| Restart marker | No user parser needed | Tests `dpgen.restart.10000` in the Task workdir |
| Workdir and files | Machine/Task configuration | Creates task directories and forward/backward lists |
| Shell branch | DP-GEN-generated | Adapter accepts only this known form |

The historical P5-E commands confirm the same DP-GEN branch shape, but their
user command was a container wrapper rather than an explicit MPI launcher:
`stageweave_p5/audits/mpi_rank_origin_1188637/task_rank_provenance.json`.

## Adapter interpretation

The Adapter first unwraps the known `/bin/bash -c` and brace packaging, then
requires:

1. a single `if [ ! -f FILE ]; then ... else ... fi` branch;
2. one explicit top-level `srun` in each branch;
3. identical nodes, total ranks, ranks-per-node, CPUs-per-rank and launcher
   options in both branches;
4. identical payloads except for one `restart 0` versus `restart 1` value;
5. no second launcher or shell sequencing inside either payload.

For the example it produces:

```text
mode=mpi
launcher=srun
total_ranks=4
ranks_per_node=2
cpus_per_rank=2
nodes=2
allow_cross_node=true
restart.file=dpgen.restart.10000
```

It also stores the complete original command and both branch payloads. A failed
check remains `original_only` (or is rejected when a nested launcher would be
unsafe); no default rank or CPU value is substituted.

## Execution and resource equality

Forward files are staged first. The restart marker is copied from the native
Task workdir into the staged workdir when it exists, and the condition is
checked there. The Adapter selects exactly one branch before launching the
scientific program.

For the example, the Scheduler receives a per-node demand of:

```text
2 ranks/node × 2 CPU/rank = 4 CPU/node
```

The stage budget is 8 CPU/node, so admission is valid. Runtime emits one Slurm
Step, for example:

```text
srun --mpi=pmix --nodes=2 --ntasks-per-node=2 --cpus-per-task=2 \
     singularity exec /apps/lammps.sif lmp -i input.lammps -v restart 0
```

The original branch `srun` is removed only after its topology has been parsed;
its application payload, container, arguments, selected restart value and I/O
contract are retained. There is no inner second `srun`. On successful
collection, the restart marker is copied back when generated, preserving the
native shared-workdir restart behavior even though the Runtime uses staging.
