# DP-GEN 0.14.0 Task Boundary Audit

This document audits DP-GEN only. `make_submission()` is treated as the output
boundary; DPDispatcher grouping, Slurm headers and scheduler behavior are out
of scope here. Sources are the vendored DP-GEN 0.14.0 code under
`provisioning/site/dpgen/`.

## Boundary contract

`provisioning/site/dpgen/dispatcher/Dispatcher.py:9-55` receives
`mdata_machine`, `mdata_resources`, `commands`, `work_path`, `run_tasks`,
`group_size`, `forward_common_files`, `forward_files`, `backward_files`,
`outlog`, and `errlog`. It creates one `Task` for every basename in
`run_tasks`, with the same joined command and file lists:

```python
command = "&&".join(commands)
Task(command=command, task_work_path=ii,
     forward_files=forward_files, backward_files=backward_files,
     outlog=outlog, errlog=errlog)
```

The resulting Task therefore contains a work-directory-relative name, one
command string, and I/O/log contracts. Stage resources are passed separately to
the `Submission` and are not attached to each Task.

`convert_mdata()` copies all non-comment keys from each stage block into
`<stage>_<key>` entries and derives `<stage>_group_size`
(`remote/decide_machine.py:25-39`). The Adapter can therefore retain the
original nested stage configuration and the flattened values, but must not
interpret the latter as Task topology.

## Train path

### Inputs controlled by the user

The relevant controls are `jdata["numb_models"]`, training/reuse/checkpoint
options, backend/model format, and `mdata["train_command"]` (default `dp`)
(`generator/run.py:1502-1568`). The user also controls stage machine/resources,
initial data and optional user forward/backward files.

### DP-GEN-generated business logic

For each model DP-GEN creates `iter.<iter>/00.train/<task-id>`
(`run.py:1571-1582`). For DeePMD 1.x--3.x it constructs a checkpoint branch:

```text
{ if [ ! -f model.ckpt<SUFFIX> ]; then
    <train_command> train input.json <init/skip flags>;
  else
    <train_command> train input.json <...> --restart model.ckpt;
  fi }
```

It wraps this as `/bin/sh -c <quoted branch>` (`run.py:1585-1609`). It then
appends freeze, and optionally compress, to the same `commands` list for the
non-pt2 path (`run.py:1625-1638`). Because the boundary joins commands with
`&&`, the normal training Task command is effectively:

```text
/bin/sh -c '<checkpoint branch>'&&<train_command> freeze[&&<compress>]
```

For `pt2`/exportable configurations, freeze/compress are instead placed in a
separate export submission (`run.py:1610-1619`, `1765-1782`). This is a
separate set of DPDispatcher Tasks with the same task directories, not a
single command that the Adapter may split arbitrarily.

### Workdir and file contract

`run_tasks` contains all model task basenames (`run.py:1644-1653`). Common
training data is expanded from `data.init` and prior `data.iters` into
`forward_common_files` (`run.py:1705-1729`). `forward_files` starts with
`input.json`, optionally adds ZBL and initialization/fine-tune files
(`run.py:1655-1678`), and user additions are appended at `1736-1738`.
`backward_files` contains `lcurve.out`, `train.log`, `checkpoint`, the frozen
model or export completion marker, the checkpoint files, and user additions
(`run.py:1680-1703`, `1736-1738`).

The training submission is:

```text
make_submission(
  mdata["train_machine"], mdata["train_resources"],
  commands=commands,
  work_path=iter.<iter>/00.train,
  run_tasks=[task.000, ...],
  group_size=mdata["train_group_size"],
  forward_common_files=expanded training data,
  forward_files=training inputs,
  backward_files=checkpoints/log/model outputs,
  outlog="train.log", errlog="train.log")
```

After completion, `post_train_dp()` symlinks each task's frozen model into
`00.train/graph.XXX<suffix>` (`run.py:1793-1815`). That symlink set is a
workflow-level control result and must be visible before Model Deviation is
released.

### Stable topology information

A user can make the training launcher explicit in `train_command`, but the
checkpoint branch and freeze/export sequencing remain DP-GEN-generated. The
normalization can safely identify a simple explicit launcher only inside each
atomic command. The complete Train command is composite and should remain
`original_only` unless separate train and export Task contracts are captured at
the DP-GEN submission boundary.

## Model Deviation path

### Inputs controlled by the user

`run_md_model_devi()` reads `mdata["model_devi_command"]`,
`model_devi_group_size`, `model_devi_resources`, model-deviation engine and
optional Plumed settings (`run.py:3096-3104`). The user controls the command
prefix, but DP-GEN supplies the input/restart arguments and branch.

### LAMMPS command construction

For the default LAMMPS engine without `nbeads`, DP-GEN creates exactly:

```text
{ if [ ! -f dpgen.restart.10000 ]; then
    <model_devi_command> -i input.lammps -v restart 0;
  else
    <model_devi_command> -i input.lammps -v restart 1;
  fi }
```

and then wraps it with `/bin/bash -c <quoted command>`
(`run.py:3133-3141`). There is no generic DP-GEN insertion of `srun`,
`mpirun`, or `torchrun`; those must be in the user command prefix if desired.

If `nbeads` is present, the structure is different: DP-GEN checks all
`dpgen.restart<bead>.10000` files in a loop and invokes `<command> -p Nx1 ...`
with `&&`, `||`, and nested shell blocks (`run.py:3135-3140`). This must be a
separate adapter template; it cannot be treated as the single-file restart
form.

For GROMACS and AMBER, DP-GEN builds different multi-command or shell-command
payloads (`run.py:3165-3235`). A LAMMPS-specific parser must reject those
forms rather than guessing.

### Workdir and file contract

`run_tasks` is every `iter.<iter>/01.model_devi/task.*` basename
(`run.py:3106-3125`). `forward_common_files` is the generated model list
`graph*<suffix>` (`run.py:3129-3131`). For LAMMPS the task forward files are
`conf.lmp` and `input.lammps`, plus optional Plumed files; backward files are
`model_devi.log`, `model_devi.out` or bead-specific outputs/logs, and either
`traj` or `all.lammpstrj` (`run.py:3143-3163`). User forward/backward files are
appended at `run.py:3237-3241`.

The exact boundary call is:

```text
make_submission(
  mdata["model_devi_machine"], mdata["model_devi_resources"],
  commands=[generated model-deviation command],
  work_path=iter.<iter>/01.model_devi,
  run_tasks=[task.* basenames],
  group_size=mdata["model_devi_group_size"],
  forward_common_files=[graph files],
  forward_files=[conf.lmp, input.lammps, optional Plumed files],
  backward_files=[model_devi outputs and trajectory files],
  outlog="model_devi.log", errlog="model_devi.log")
```

The restart test is evaluated in the Task work directory. If StageWeaver stages
files, the Adapter/Runtime must stage an existing restart marker before testing
it and preserve a newly generated marker if native DPDispatcher would leave it
in the shared Task directory.

### Stable topology information

The stable user-controlled part is the command prefix. With a normalized
prefix such as:

```text
srun -N2 -n4 -c2 --mpi=pmix singularity exec /apps/lammps.sif lmp
```

both DP-GEN branches contain the same explicit topology. The Adapter can then
extract 2 nodes, 4 total ranks, 2 ranks/node and 2 CPUs/rank, while preserving
both restart payloads. It must not infer topology from `cpu_per_node`.

The historical P5-E command used a container/script wrapper instead:

```text
/bin/bash -c '{ if [ ! -f dpgen.restart.10000 ]; then bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash .../task_exec_p4.sh md -i input.lammps -v restart 0; else ... restart 1; fi }'
```

That command contains no explicit MPI topology and is correctly `original_only`.

## FP path

### Inputs controlled by the user

`run_fp()` selects behavior from `jdata["fp_style"]`, `fp_params`,
`fp_pp_files`, and `mdata["fp_command"]` (`run.py:5233-5397`). The user
provides the executable prefix and machine/resource configuration; DP-GEN
selects the style-specific file contract and may add style-specific command
fragments.

For ABACUS, DP-GEN uses forward files `INPUT`, `STRU`, `pporb`, and optionally
`KPT`, with backward files `output` and `OUT.ABACUS` (`run.py:5272-5293`). VASP,
QE, SIESTA, CP2K, PWmat, Amber/diff and custom styles have different contracts
in the neighboring branches.

### Command and boundary

`run_fp_inner()` starts from `mdata["fp_command"]` and submits one command
string for every FP task (`run.py:5156-5212`). The normal ABACUS command is
therefore the user command prefix unchanged; the DP-GEN logic is primarily the
style-specific input preparation and output checker. Amber/diff is an exception:
DP-GEN concatenates multiple commands and data-processing operations before
submission (`run.py:5180-5201`).

The common boundary call is:

```text
make_submission(
  mdata["fp_machine"], mdata["fp_resources"],
  commands=[fp_command],
  work_path=iter.<iter>/02.fp,
  run_tasks=[task.* basenames],
  group_size=mdata["fp_group_size"],
  forward_common_files=style-specific common files,
  forward_files=style-specific input files,
  backward_files=style-specific output files,
  outlog=style-specific log name,
  errlog=style-specific log name)
```

The task directories are generated by `make_fp()` and style-specific makers;
FP tasks are selected candidates, so the number of Tasks is data-dependent.
`post_fp()` converts successful outputs to `data.<system>` and checks failed
fraction (`run.py:5400-5570`). The Adapter must not use a task's mere process
exit as scientific completion.

### Stable topology information

A direct serial FP executable can be marked `original_only` unless the user
explicitly supplies a validated launcher template. The Adapter must not infer
MPI rank count from `cpu_per_node`, `group_size`, or ABACUS input files.

## Evidence from P5-E

The captured provenance archive
`stageweave_p5/audits/mpi_rank_origin_1188637/task_rank_provenance.json` shows:

- Train: one composite checkpoint/train/freeze command per model.
- MD: the exact DP-GEN `/bin/bash -c` restart branch, with a shell/container
  wrapper as the user command prefix.
- FP: a shell/container wrapper command.

The archive is evidence of the StageWeaver capture path. It is not evidence of
a native DPDispatcher Slurm-generated script because the P5-E machine context
was `Shell`/`LocalContext`.

## Minimal Adapter design

The Adapter should operate at the `make_submission()` boundary and produce one
TaskSpec per DPDispatcher Task:

```yaml
task_id: iter0.md.task.000.000000
stage: model_devi
workdir: <work_path>/<task_work_path>
command:
  original: <exact Task.command>
  payload: <validated branch payloads or original command>
execution:
  status: resolved | original_only | reject
  mode: mpi | direct | composite | unknown
  launcher: srun | mpirun | torchrun | direct | shell
  total_ranks: optional
  ranks_per_node: optional
  cpus_per_rank: optional
  restart:
    marker: optional
    branches: optional
resources:
  stage_budget: <mdata_resources copied verbatim>
io:
  forward_common_files: <exact list>
  forward_files: <exact list>
  backward_files: <exact list>
  outlog: <exact value>
  errlog: <exact value>
scientific:
  atomic: true
  parser_provenance: source_template_id
```

The Adapter may resolve only source-grounded templates:

1. Train checkpoint branches are preserved as composite/original-only unless
   train and export submissions are separately captured.
2. LAMMPS `nbeads`-absent restart branches may be resolved when both branches
   contain the same explicit launcher topology and differ only in restart value.
3. LAMMPS `nbeads` loop, GROMACS, AMBER/diff and arbitrary wrappers remain
   original-only until a separate source-backed template is designed.
4. FP remains original-only by default; style-specific output validation stays
   in the DP-GEN Adapter/post-processing layer.

The Scheduler consumes only normalized fields and never parses commands. The
Runtime stages the exact file contract, evaluates an approved restart marker in
the staged Task workdir, chooses one payload, and starts one Job Step. It must
record the original command and selected branch for replay. No DP-GEN source
change is required.
