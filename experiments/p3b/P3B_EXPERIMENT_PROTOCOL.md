# P3-B protocol

- Workload: eight distinct POSCAR systems derived from the P2 data, four native DP-GEN model-devi temperatures per system, 1200 LAMMPS steps, one native CPU ABACUS FP candidate per selected system.
- Reference: native DP-GEN/DPDispatcher MD→Select→FP→post_fp, generated before any strategy case. The reference is a gate, not a timing baseline for claims.
- Strategies: FIFO registration order and ETA-LPT descending predicted duration. Both use the same Adapter, task contracts, resources, node and input bytes. Each is repeated three times in one fresh Allocation.
- Predictor: closed P3-A task summary only at construction; static input scale and requested resources; each completion appends absolute/signed error, percentage error and cold-start flag. Current run measurements are never read before prediction.
- Scope: no initial retraining or next training execution; `make_train` only prepares next-round inputs as in P3-A. No performance result is assumed.
- Evidence: raw stdout/stderr, sqlite, `lifecycle.jsonl`, `adapter_events.jsonl`, each transfer/step JSON, ETA error JSONL, GPU monitor and accounting.
