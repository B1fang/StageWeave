# P5-F Scientific RNG Integration Report

The real Adapter worker now binds scientific streams at the actual DP-GEN
boundaries:

- `train`: `make_train` / `run_train`, logical ID `(iteration, "train")`;
- `md`: `make_model_devi` / `run_model_devi`, logical ID `(iteration, "md")`;
- `select`: `make_fp` in the per-System view, logical ID
  `(iteration, "select", system_id)`.

The worker is [control.py](../scripts/control.py). It records
the master seed, logical IDs and derived seed in `scientific_rng.jsonl`. The
existing DP-GEN scientific functions remain the implementation of Train, MD
and FP selection; only their module-local RNG references are bound.

## Local real DP-GEN check

`stageweave_p5/scripts/p5f_rng_real_path.py` uses the preserved P2 scientific
fixture, calls the real DP-GEN 0.14.0 `make_fp`, and creates real ABACUS FP
input directories in temporary copies. It also calls the real DPDispatcher
1.1.0 `Submission.generate_jobs()`.

With master seed `20261119`:

- System 0: 7 candidates, 1 FP task;
- System 1: 121 candidates, 1 FP task;
- Select order `0 → 1` and `1 → 0`: identical per-System candidate and FP
  input hashes;
- DPDispatcher job generation: did not advance the adapter-owned scientific
  stream;
- NumPy path: module-local Generator binding was used.

The machine-readable result is `reports/p5f_rng_real_path.json`.

The local real-path checks are **PASS**. The full control-plane suite is
**55/55 PASS** with `PYTHONPATH=provisioning/site:.`.

## Scope boundary

The historical P5-E driver now uses the same provider for its worker calls,
but a two-round Controlled Baseline versus StageWeave Slurm run has not yet
been submitted. The current local fixture check does not execute Train, MD or
ABACUS numerics; it validates real DP-GEN generation and FP input semantics.
The `shuffle_poscar` NumPy path is covered only when the adapter passes the
explicit NumPy binding; unsupported random configurations remain outside the
claim.
