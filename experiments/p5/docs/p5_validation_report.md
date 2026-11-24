# StageWeaver P5 Adapter Validation Report

## Implemented

- Added `taskbridge/execution.py`, a conservative application-level command
  analyzer.
- `taskbridge/dpgen.py` now normalizes every captured Task and records
  `contract.execution`, stage budget, parser status and placement policy.
- Extended `TaskSpec` with adapter provenance (`execution_mode`,
  `placement_policy`, `total_ranks`, `dcus_per_rank`).
- Added admission handling in `taskbridge/multinode.py`:
  - `reject` contracts fail before placement.
  - `original_only` contracts reserve the complete single-node stage budget and
    use one runtime step with `cpus_per_rank=reserved_cpu`; no cross-node/rank
    remapping is inferred.
  - Explicit MPI launcher names are mapped to the Runtime's MPI step mode.
- `MultiNodeSlurmRuntime` now uses a staged `payload.sh` execution boundary.
  The captured command is preserved as a complete shell payload, so composite
  Train/Restart/Freeze commands are not reparsed after an appended redirect.
  Explicitly resolved `srun`/MPI commands still use the normalized application
  payload and do not receive a second launcher.

## Command policy

The adapter resolves only shell-free commands with explicit topology:

- `srun`: nodes, rank count, and `cpus-per-task` are mandatory.
- `mpirun`/`mpiexec`: total ranks, ranks per node (or derivable node count),
  and CPUs per rank are mandatory.
- `torchrun`: `nnodes`, `nproc-per-node`, and `cpus-per-task` are mandatory;
  its topology is parsed, but the current Runtime refuses automatic torchrun
  remapping until a dedicated DDP launch path is validated.

Direct executables, `bash -c`, arbitrary wrappers and composite commands are
`original_only`. They retain the exact command, work directory, forward files,
backward files, environment/container entrypoint and ordering. They cannot be
used for automatic rank remapping.

## Tests

Command:

```bash
PYTHONPATH=provisioning/site:.:$PYTHONPATH \
  python3 -m unittest discover -s taskbridge/tests -q
```

Result: **51 tests passed** locally after the payload-script and relayout/RNG
audit additions.

Coverage includes explicit `srun`, `mpirun`, and `torchrun` parsing; the source-grounded DP-GEN
restart template; staging-time branch selection; direct and composite wrapper rejection; nested-launcher rejection; missing rank/CPU rejection without guessing;
stage-resource conflicts; memory/group/parallel-degree metadata; TaskSpec
capture; workdir/I/O contracts; single-node and multi-node ledger placement;
heterogeneous MPI steps; runtime payload de-duplication; and resource recovery.

## P5-E/F current execution attempt

The corrected P5-E script was synchronized to the user-owned allocation
directory. It records multi-node initialization metadata, keeps TaskSpec
scientific/resource provenance, and caches the immutable 8.1 GiB vendor image
under `.p5e_assets` instead of copying it per job. Slurm Job `1198426` then
completed the new two-node closure: 2 Train, 4 MD, 2 dynamic FP Tasks and
`post_fp`, with exit code 0 and a zero final ledger. Candidate/FP inputs and
`record.dpgen` matched the native reference; labels were within `1e-8` and
NumPy RNG matched. Python `random` retained the known index difference
(Native=2, StageWeave=17), so exact Python RNG equivalence is still open.

## Historical P5-E replay

The existing 1188637 provenance archive was re-analyzed with the new parser.
All eight historical tasks are `original_only`:

- Train: composite restart/train/freeze container wrapper.
- Model deviation: restart branch and container wrapper.
- FP: shell/container wrapper.

This is the expected safe result. The archive does not contain a native
DPDispatcher Slurm-generated script for those tasks, so it cannot establish a
native DP-GEN rank layout. It only proves the actual StageWeaver outer step
argv used in that historical run.

## Remaining limitations

1. A single-node Slurm smoke submission was attempted after syncing the
   adapter/runtime files to the user-owned P5 directory. The partition rejected
   the first CPU-only request because its QOS requires at least one DCU. The
   corrected request (`cpu=2`, `mem=4G`, `gres/dcu=1`) was accepted as job
   1197623, but remained pending for priority and was cancelled before node
   execution. `sacct` confirms the requested accounting shape
   (`cpu=2,mem=4G,gres/dcu=1,node=1`); no compute-node Step result is claimed.
   Real DCU/MPI launcher compatibility therefore remains unverified.
2. `torchrun` is parsed for provenance but is intentionally blocked from Runtime
   remapping until its multi-node worker semantics are separately validated.
3. Arbitrary shell wrappers remain original-only. Their actual application
   CPU/rank usage must be supplied by an application-specific rule or observed
   from a validated native launcher.
4. The default DPDispatcher Slurm backend still maps `cpu_per_node` to
   `--ntasks-per-node`; it does not itself emit `--cpus-per-task` or `--mem`.
   The adapter does not modify DPDispatcher.
5. Resource completion validation remains application-specific; parser success
   does not prove that an application consumed every allocated CPU/DCU.

## Acceptance status

- Phase 1 source and historical audit: **PASS**.
- Phase 2 TaskSpec/Adapter contract: **PASS for the supported command subset**;
  opaque commands are explicitly original-only.
- Phase 3 local implementation: **PASS**.
- Phase 4 local regression: **PASS (51 tests)**.
- Real Slurm submission/QOS contract: **PASS** for the corrected minimal
  request; the partition requires at least one DCU.
- Real compute-node Job Step execution after this refactor: **NOT VERIFIED**;
  job 1197623 never left `PENDING (Priority)` and was cancelled. A future
  controlled allocation must run the smoke task before enabling remapping in
  production DP-GEN runs.
