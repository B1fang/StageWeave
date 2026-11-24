# P4 Resource Utilization & Scheduling Opportunity Audit

Case: `stageweave_p4/results/run_1170724/stageweave`

Allocation: **16 CPU / 40960 MiB / 2 DCU**; task wall span: **991.825 s**.

| Resource | Peak reserved | Time-weighted reservation |
|---|---:|---:|
| cpus | 16 | 97.73% |
| memory_mib | 40960 | 97.73% |
| dcus | 2 | 97.73% |

Task counts: `{'train': 2, 'md': 32, 'fp': 8}`.
Maximum reconstructed Ready count: **30**; immediately launchable: **0**; resource blocked: **30**.

## Conservative categories

DAG-limited idle: **23.691 s**.
Ready but resource-limited: **880.776 s**.
Window with an immediately launchable task: **4.544 s**.

P4 FIFO did not persist selected/skipped decisions. These values are reconstructed from lifecycle intervals, graph snapshots, and SQLite dependency lists.

GPU diagnostic: `{"interpretation": "diagnostic counter only; Slurm DCU reservation is not hardware utilization", "max_hcu_use_pct": 98.8, "max_vram_used_mib": 715.0, "mean_hcu_use_pct": 0.02769047619047619, "samples": 4200}`. Slurm DCU reservation is not hardware utilization.
