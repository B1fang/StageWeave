# StageWeaver P5 Execution Semantics Audit

## Scope and versions

This audit covers the vendored DP-GEN 0.14.0 and DPDispatcher 1.1.0 sources under
`provisioning/site/`.  The historical runtime evidence is the P5-E run 1188637
(`stageweave_p5/audits/mpi_rank_origin_1188637/`).  The historical P5-E StageWeaver
path used `Shell`/`LocalContext`; it is not evidence of a native DPDispatcher
Slurm backend run.

## Information scopes

| Scope | Source | Meaning | Not a Task rank description |
|---|---|---|---|
| Stage/Submission | `mdata[stage].resources` | Budget and job-generation policy shared by a DPDispatcher Submission | `group_size`, `para_deg`, and `cpu_per_node` do not identify one scientific Task's MPI world |
| DPDispatcher Job | `Resources` plus `Machine` | Allocation/header and task grouping policy | A Job may contain multiple DPDispatcher Tasks |
| DPDispatcher Task | `Task.command`, `task_work_path`, file lists, logs | Payload and I/O contract | The Task object has no per-task `Resources` field in `dpgen/dispatcher/Dispatcher.py` |
| Slurm Job Step | `srun` arguments in a command/wrapper or Runtime | Actual rank/CPU/GPU launch layout | Must be observed from the launcher, not inferred from the parent allocation |
| Scientific process | DeePMD/LAMMPS/ABACUS/launcher output | Actual process/rank/thread behavior | Requires runtime evidence or application logs |

`convert_mdata()` copies all non-comment keys in each stage block into flattened
`<stage>_<key>` entries (`provisioning/site/dpgen/remote/decide_machine.py:25-39`).
`make_submission()` then loads the whole resource dictionary into one
`dpdispatcher.Resources` object and constructs Tasks with command, work path and
file lists (`provisioning/site/dpgen/dispatcher/Dispatcher.py:9-55`).

## Resource request chain

`Resources` has core fields `number_node`, `cpu_per_node`, `gpu_per_node`,
`queue_name`, and `group_size`, plus `para_deg`, script/environment controls,
custom flags, and backend-specific `kwargs`
(`provisioning/site/dpdispatcher/submission.py:1984-2053`).  The current Slurm
backend maps only these core fields into its default header:

```text
number_node   -> #SBATCH --nodes
cpu_per_node  -> #SBATCH --ntasks-per-node
 gpu_per_node -> #SBATCH --gres=gpu:<n> (or custom_gpu_line)
queue_name    -> #SBATCH --partition
```

Evidence: `provisioning/site/dpdispatcher/machines/slurm.py:47-69`.  The default
header does not emit `--cpus-per-task` or `--mem`.  Memory and DCU-specific flags
therefore require custom flags/header or a command-level launcher.

`group_size` controls how many DPDispatcher Tasks are grouped into a generated
Job.  `para_deg` controls how many command bodies are allowed to run concurrently
inside that Job (`provisioning/site/dpdispatcher/machine.py:615-637`).  Neither
field is an MPI rank count.

## Task construction and execution chain

The DP-GEN generator creates stage-specific command strings and file lists, then
calls `make_submission()`:

- Train: `make_train_dp()`/`run_train_dp()` create training and optional export
  submissions; checkpoint/restart and freeze/export are separate command phases
  and are retained in the command/file contract
  (`provisioning/site/dpgen/generator/run.py:1113-1185`, `1494-1525`,
  `1700-1805`).
- Model deviation: `make_model_devi()` creates per-system task directories and
  `run_model_devi()` calls `make_submission()` with the generated LAMMPS command
  and forward/backward files (`run.py:2186-2225`, `3220-3290`).
- FP: `make_fp()` creates selected FP task directories; `run_fp_inner()` uses
  `mdata["fp_command"]`, its file contract and `fp_resources`, and submits one
  DPDispatcher Task per FP directory (`run.py:4990-5050`, `5140-5240`).

The command can be a direct executable, a launcher command, or a shell wrapper.
It can also contain ordered commands joined with `&&`; Train commonly has a
train/restart phase followed by freeze/export.  DPDispatcher does not parse the
command into rank metadata; the command is placed in the generated script body.

## Native versus current StageWeaver path

Native DPDispatcher Slurm would generate a batch header from `Resources` and put
the unmodified Task command in the Job body.  A static generated script is the
right evidence when no native Slurm run record exists; it must not be conflated
with a Shell/LocalContext run.

The StageWeaver capture hook currently creates a `TaskSpec` from the native Task
and stores the complete file and resource contract
(`taskbridge/dpgen.py:35-73`).  Before this audit, the placement fields remained
at `TaskSpec` defaults (`nodes=1`, `ranks_per_node=1`, `cpus_per_rank=1`,
`launcher="shell"`; `taskbridge/core.py:8-31`).  The P5-E evidence shows the
consequence: the captured train/MD/FP commands were shell/container wrappers,
while the StageWeaver Runtime launched an outer step with
`--ntasks-per-node=1 --cpus-per-task=1`.  The original stage budget was 8 CPU,
20 GiB and one DCU for Train/MD, and 8 CPU/20 GiB/zero DCU for FP, but these
values were not Task-level rank metadata.

Historical evidence: `stageweave_p5/audits/mpi_rank_origin_1188637/task_rank_provenance.json`
records the captured command, original resource dictionary, default topology and
actual Runtime argv for all eight tasks.  It records one Slurm step task per
StageWeaver launch; it does not establish that DP-GEN's original application
would have used that topology under a native Slurm wrapper.

## Stage comparison

| Stage | Resource budget observed | Captured command form | Safe topology conclusion |
|---|---|---|---|
| Train | 1 node, 8 CPU, 1 DCU, 20 GiB, group 1, para 1 | restart branch + DeePMD train + freeze via shell/container wrapper | Rank/CPU per Task not encoded; preserve atomic command; no automatic rank remap |
| Model deviation | 1 node, 8 CPU, 1 DCU, 20 GiB, group 1, para 1 | restart branch + LAMMPS wrapper | Same; LAMMPS MPI layout must come from its actual launcher/configuration |
| FP | 1 node, 8 CPU, 0 DCU in stage config, 20 GiB | ABACUS CPU wrapper in the historical run | ABACUS process topology is application/build-specific; do not infer ranks from `cpu_per_node` |

## Defects identified

1. Job/Submission resources were treated as Task resources.
2. `cpu_per_node` was implicitly treated as rank/CPU-per-rank information.
3. TaskSpec default topology could silently drive placement.
4. Shell/LocalContext wrappers were not distinguished from native Slurm command
   semantics.
5. The Runtime could add a second launcher around a command that already embeds a
   launcher or wrapper.
6. Memory and DCU requests were not guaranteed to reach the actual Job Step.
7. Composite Train commands (restart/train/freeze) must remain atomic.
8. Unsupported command forms need an explicit admission state instead of guessed
   rank/CPU values.

## Audit conclusion

A reliable Adapter must normalize command-level execution semantics separately
from Submission resources.  Explicit, validated launcher templates may receive
Task-level rank placement.  Direct commands and arbitrary wrappers must retain the
original payload and be marked `original_only`; the Scheduler must not parse or
rewrite them.  Unknown CPU/rank requirements are an admission failure for
automatic remapping, not a reason to invent defaults.
