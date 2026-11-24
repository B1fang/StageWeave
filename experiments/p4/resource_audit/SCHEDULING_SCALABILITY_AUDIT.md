# StageWeave Scheduling Scalability Audit

This audit reads the saved P4 artifacts for the three 4-DCU Joint-labeled
runs, the three 4-DCU FIFO runs, and the six 1-DCU runs. No scheduler code was
changed and no workload was rerun. The machine-readable result is
[`results/scalability_audit.json`](results/scalability_audit.json), generated
by [`scripts/audit_scalability.py`](scripts/audit_scalability.py).

The later validation submission `1187752` is recorded separately under
`results/scalability_raw/resource_1187752_joint_4_r1/`. Its batch allocation
record shows that the command line omitted CPU and memory requests and received
only the default allocation; the native reference failed before StageWeave
initialization with `Memory required by task is not available`. It is excluded
from all strategy results and no replacement job was submitted.

## 4 DCU anomaly

The three runs named `joint_4` requested the expected Slurm allocation:

| Run group | Slurm request | Capacity evidence in saved log | Maximum simultaneous Tasks |
|---|---:|---:|---:|
| Joint-labeled, 3 runs | 32 CPU / 80 GiB / 4 DCU | **No initialization capacity record** | **2** |
| FIFO, 3 runs | 32 CPU / 80 GiB / 4 DCU | No initialization capacity record in this audit set | 4 |

`allocation.txt` records both `ReqTRES` and `AllocTRES` as 32 CPU / 80 GiB / 4
DCU for all three historical Joint-labeled runs. The `free` field in their
`task_started` records is a post-launch remainder; after two 1-DCU Tasks,
`free.dcus=2` is consistent with a 4-DCU pool and cannot be used to recover the
total capacity. The old artifacts have no runtime initialization record, so
the StageWeave capacity at construction time is **unknown**. The same caveat
applies to the old FIFO artifacts.

The corresponding StageWeave spans are:

| Strategy label | Run 1 | Run 2 | Run 3 | Mean |
|---|---:|---:|---:|---:|
| FIFO, 4-DCU allocation | 526.82 s | 530.35 s | 525.16 s | 527.44 s |
| Joint label, 4-DCU allocation | 961.10 s | 960.11 s | 969.26 s | 963.49 s |

The apparent loss of 4-DCU scaling therefore cannot yet be explained by a
capacity mismatch. There is a separate artifact problem. The 4-DCU
Joint-labeled lifecycle records contain only the FIFO
`task_started` fields (`time`, `resources`, `free`) and no `predicted_s`,
`prediction_source`, or `cold_start`; they also have no `eta_errors.jsonl`.
The 1-DCU Joint runs do contain those JointScheduler fields. Therefore the
saved 4-DCU artifacts do not provide evidence that the JointScheduler was
actually active; they are consistent with an older or FIFO execution path.
The historical submission environment does not preserve enough information to
identify whether the missing `SW_DCUS`/strategy export or an older code copy was
responsible.

The per-System timeline shows that each 4-DCU Joint-labeled run registered FP
about 10.4–11.2 s after that System's last MD completed, but the FP Tasks did
not start until the MD tail had reached System 7. For run 1, the FP start delay
after registration was 686.60, 597.01, 507.12, 409.87, 319.68, 222.29,
131.32 and 34.74 s for Systems 0–7. This is a real observed lack of MD/FP
overlap, but the saved `event_epochs.jsonl` contains only `(kind, subject)`
event lists. It has no Ready set, resource snapshot, candidate combinations or
packing objective values. Consequently it is impossible to attribute this
delay specifically to Joint ResourcePacking from these logs.

For Joint run 1, the first graph snapshot after MD publication contains 32 MD
Tasks: 2 are `running` and 30 are `pending` (the Train scope has completed and
all MD scopes are sealed). The next launches remain at two concurrent Tasks.
The old lifecycle record has only a post-start `free` field; after the second
1-DCU launch it is zero. It does not contain total capacity, `free_before`,
reserved resources, or the Scheduler's selected set. Thus the three requested
diagnostics have the following evidence status:

| Diagnostic | Evidence |
|---|---|
| Runtime initialization total | **Unknown**: no initialization record was persisted |
| 32 MD ready, maximum two running | **Observed** in graph/lifecycle records |
| FIFO vs JointScheduler instance | **Unknown**: no Scheduler class or ETA telemetry was persisted |
| Why Task 3/4 were not launched | **Unknown**: no selection/resource snapshot; post-start `free=0` alone is insufficient |

**4-DCU conclusion: INCONCLUSIVE for JointScheduler scalability.** The
allocation itself is confirmed as 4 DCU, but the old logs do not establish the
StageWeave initialization capacity, instantiated Scheduler class, or why a
third/fourth MD was not selected. The new initialization and per-Task logs are
needed before attributing the result to FIFO, Joint, or ResourcePacking.

## 1 DCU anomaly

All six 1-DCU allocation records request 8 CPU / 20 GiB / 1 DCU and have a
maximum of one active Task, as expected. The native configurations
are identical across all six runs: `group_size=1`, `para_deg=1`, 8 CPUs, one
DCU for Train/Model Devi and zero DCU for FP.

The large FIFO difference is an outlier run, not a stable strategy effect:

| Run | Native makespan | StageWeave span | Native Model Devi `Loop time` mean |
|---|---:|---:|---:|
| FIFO r1 | 2006.45 s | 1913.52 s | 5.53 s |
| **FIFO r2** | **4489.91 s** | **4852.33 s** | **25.89 s** |
| FIFO r3 | 2004.08 s | 1887.61 s | 5.51 s |
| Joint r1 | 1985.28 s | 1900.44 s | 5.55 s |
| Joint r2 | 1985.75 s | 1905.13 s | 5.53 s |
| Joint r3 | 1976.24 s | 1910.90 s | 5.53 s |

FIFO r2 also has native Train 650.31 s versus about 218 s in the other FIFO
runs and native FP 531.76 s versus about 130 s. Its StageWeave MD task mean is
104.36 s versus about 50 s, and its FP task mean is 59.78 s versus about 15 s.
The adapter log records `make_md` taking 226.90 s and `post_train` 33.63 s in
that run, while the corresponding normal runs are about 5–6 s. The allocation
was on node `f11r4n07`; the normal FIFO repeats used different nodes. This is
evidence of a run-wide execution or node interference event, not a change in
DPDispatcher grouping or a one-DCU scheduling opportunity. The logs do not
retain enough Slurm step accounting to distinguish queue wait, node contention,
or device/runtime interference exactly.

**1-DCU conclusion: the FIFO-vs-Joint native gap is an environmental outlier;
it must not be attributed to Joint.** The Joint repeats are internally stable,
and both strategies have no DCU concurrency at this scale.

## What the existing logs can and cannot establish

The audit can establish task intervals, maximum concurrent Tasks, reserved
resource sums, FP registration/start times, native stage totals, and native MD
task wall-time variation. Slurm GRES reservation is treated as a reservation,
not as DCU hardware utilization.

The saved P4 event journal does not include per-epoch Ready queues, selected or
skipped candidates, resource snapshots, or ResourcePacking objective values.
Therefore a packing-level explanation cannot be reconstructed offline from
this experiment. The result is stored as an explicit limitation rather than
filled with inferred data.

The next valid experiment is a corrected 4-DCU Joint-only regression with
persisted `SW_STRATEGY`, requested/effective capacity, Joint ETA telemetry and
per-epoch packing decisions. It should be compared with the already valid
4-DCU FIFO runs; the 1-DCU FIFO r2 run should be retained as an environmental
outlier and excluded from strategy means unless a controlled repeat on the same
node is available.
