# StageWeave Resource Utilization & Scheduling Opportunity

This directory contains the offline audit and the reproducible Slurm matrix
launcher for the resource-utilization experiment. The audit uses the saved
P4 `1170724` lifecycle, event, Manager SQLite, and GPU monitor records. It
does not treat Slurm GRES reservation as device utilization.

## Offline audit

```bash
python3 scripts/audit_p4_resources.py \
  ../stageweave_p4/results/run_1170724/stageweave \
  --gpu-timeseries ../stageweave_p4/results/run_1170724/gpu_timeseries.jsonl \
  --output results/run_1170724_resource_audit
```

The command writes JSON, CSV, and a Markdown report. It reconstructs resource
occupancy from lifecycle intervals, ready queues from graph snapshots plus
Manager dependencies, Future Scope states, resource-blocked versus
immediately launchable tasks, and task ready-to-start delays.

## Slurm matrix

`scripts/session_resource.sbatch` is a parameterized wrapper around the
existing P4 integration. It accepts `SW_DCUS=1|2|4`, scales the allocation to
8/16/32 CPUs and 20/40/80 GiB, and accepts `SW_STRATEGY=fifo|joint`.
The science input and TaskSpecs remain the P4 8 System × 4 MD workload.

The requested matrix is 3 repeats × 3 DCU sizes × 2 strategies. A CPU-ABACUS
FP variant is supplied separately and must pass scientific comparison before
its timing is used.

For a 4-DCU run, CPU, memory and GRES must all be requested on the `sbatch`
command line; `SW_CPUS` and `SW_MEM_MIB` only configure the StageWeave ledger:

```bash
sbatch --gres=dcu:4 --cpus-per-task=32 --mem=80G \
  --export=ALL,SW_DCUS=4,SW_CPUS=32,SW_MEM_MIB=81920,SW_STRATEGY=joint,SW_REPEAT=1 \
  stageweave_resource/scripts/session_resource.sbatch
```

The final Sugon run set is summarized by `results/matrix_summary.csv` and
`results/matrix_summary.md`.  The aggregator detects CPU-FP heterogeneity from
the actual ABACUS device marker in the saved runtime log, rather than from the
DP-GEN machine template's generic `gpu_per_node` field.

## Scheduling scalability audit

The saved anomaly runs are audited without rerunning them:

```bash
python3 scripts/audit_scalability.py results/scalability_raw/resource_* \
  --output results/scalability_audit.json
```

The detailed conclusion is in `SCHEDULING_SCALABILITY_AUDIT.md`. The old
4-DCU artifacts confirm the Slurm 4-DCU allocation, but do not persist the
StageWeave initialization capacity or Joint ETA/selection telemetry. Their
post-launch `free` values cannot be used as total-capacity evidence. The audit
also isolated the 1-DCU FIFO outlier as a run-wide task slowdown rather than a
stable strategy difference.

The runtime logging and startup-gate changes are documented in
`P4_CONFIGURATION_CREDIBILITY.md`.
