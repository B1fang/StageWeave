# P4 Resource Utilization & Scheduling Opportunity Audit

Case: `stageweave_resource/results/credible_joint4_1187912/stageweave`

Allocation: **32 CPU / 81920 MiB / 4 DCU**; task wall span: **526.937 s**.

| Resource | Peak reserved | Time-weighted reservation |
|---|---:|---:|
| cpus | 32 | 85.80% |
| memory_mib | 81920 | 85.80% |
| dcus | 4 | 85.80% |

Task counts: `{'train': 2, 'md': 32, 'fp': 8}`.
Maximum reconstructed Ready count: **28**; immediately launchable: **0**; resource blocked: **28**.

## Conservative categories

DAG-limited idle: **111.505 s**.
Ready but resource-limited: **396.821 s**.
Window with an immediately launchable task: **6.583 s**.

P4 FIFO did not persist selected/skipped decisions. These values are reconstructed from lifecycle intervals, graph snapshots, and SQLite dependency lists.

GPU diagnostic: `{"interpretation": "diagnostic counter only; Slurm DCU reservation is not hardware utilization", "max_hcu_use_pct": null, "max_vram_used_mib": null, "mean_hcu_use_pct": null, "samples": 0}`. Slurm DCU reservation is not hardware utilization.
