# P4 Runtime Configuration Credibility

The runtime now records and validates the allocation contract before launching
the first scientific Task. The implementation is in
[`stageweave_p4/scripts/integration_p4.py`](../scripts/integration_p4.py),
[`taskbridge/slurm.py`](../../../taskbridge/slurm.py), and
[`taskbridge/rulebased.py`](../../../taskbridge/rulebased.py).

`runtime_initialization.json` records the allocation ID, node, `ReqTRES`,
`AllocTRES`, StageWeave capacity, `SW_*`/Slurm environment, Scheduler class,
ETA status, and a Git/source hash. The startup gate rejects a 4-DCU run unless
the StageWeave pool and actual Slurm allocation both report 4 DCU. It also
rejects a Joint run unless the instantiated class is exactly
`JointScheduler` and its online ETA output is enabled.

Each new `task_started` record contains `task_resources`, `free_before`,
`free_after`, `reserved_before`, `reserved_after`, `running_tasks`,
`selected_tasks`, `capacity`, and `free_semantics="after_start"`. The legacy
`free` field remains as an alias for `free_after`. The offline audit no longer
uses legacy post-start `free` values to infer total capacity.

Local verification passes all 20 control-plane tests.

The single configuration-credible 4-DCU Joint regression is documented in
[`P4_CREDIBLE_JOINT4_RESULT.md`](P4_CREDIBLE_JOINT4_RESULT.md). Job `1187912`
completed with a 32 CPU / 80 GiB / 4 DCU allocation, instantiated
`JointScheduler`, reached four concurrent MD Tasks, and passed the scientific
reference comparison. It is one valid regression result, not a repeated
performance claim.

The attempted validation job `1187752` did not reach StageWeave. Its submission
requested `--gres=dcu:4` but omitted `--cpus-per-task=32` and `--mem=80G`; Slurm
allocated the default 1 CPU / 3888 MiB / 1 DCU, and the native Train reference
failed before initialization. No replacement job was submitted. Historical
4-DCU Joint runs remain **inconclusive** for initialization capacity and
Scheduler identity because they predate these records.
