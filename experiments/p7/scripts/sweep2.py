"""P7 sweep v2: exclusive whole nodes, rate-based runtime with the measured
FP-FP / FP-MD interference (exclusive_model.ExclusiveModel).

Compares scheduling policy (fifo, critical_path) x node placement (best_fit,
spread, interference_aware) on full-node-scale DP-GEN workloads.
"""
from __future__ import annotations

import json
import statistics
import sys
from dataclasses import asdict, replace
from pathlib import Path

import exclusive_model  # registers 'interference_aware'
from dpgen_sim import Allocation, CostModel, Workload, run_case
from exclusive_model import ExclusiveModel

OUT = Path(__file__).resolve().parents[1] / 'results'
NODE = (128, 128 * 3888, 8)
RANKS = {32: 8, 54: 8, 64: 16, 96: 16, 128: 16}

SCENARIOS = {
    # 8 Systems, 4 temps (32 MD on 16 DCUs), 6 FP/System (48 FP)
    'X1_production': Workload(systems=[32, 54, 64, 96, 128, 96, 64, 54], temps=4, models=4,
                              fp_per_system=6, fp_ranks=RANKS, iterations=2),
    # FP-heavy: 12 FP/System (96 FP)
    'X2_fp_heavy': Workload(systems=[32, 54, 64, 96, 128, 96, 64, 54], temps=4, models=4,
                            fp_per_system=12, fp_ranks=RANKS, iterations=2),
    # large Systems only, 32-rank FPs
    'X3_large_wide': Workload(systems=[96, 128, 96, 128, 96, 128], temps=4, models=4,
                              fp_per_system=8, fp_ranks={96: 32, 128: 32}, iterations=2),
    # few, very heterogeneous Systems (critical path dominated)
    'X4_skewed': Workload(systems=[32, 32, 54, 128], temps=4, models=4,
                          fp_per_system=8, fp_ranks=RANKS, iterations=2),
}
VARIANTS = [('fifo', 'best_fit', 'ema'), ('fifo', 'spread', 'ema'), ('fifo', 'interference_aware', 'ema'),
            ('critical_path', 'best_fit', 'oracle'), ('critical_path', 'spread', 'oracle'),
            ('critical_path', 'interference_aware', 'oracle')]


def main(seeds=(0, 1, 2), jitter=0.10):
    OUT.mkdir(parents=True, exist_ok=True)
    cost = replace(CostModel(), jitter=jitter)
    model = ExclusiveModel()
    alloc = Allocation([NODE, NODE])
    results = {}
    for name, wl in SCENARIOS.items():
        rows = []
        for policy, placement, pred in VARIANTS:
            runs = [run_case(wl, alloc, cost, policy, predictor=pred, seed=s, model=model, placement=placement)
                    for s in seeds]
            ms = [r['makespan_s'] for r in runs]
            rows.append({'policy': policy, 'placement': placement, 'predictor': pred,
                         'makespan_mean': round(statistics.mean(ms), 1), 'makespan_sd': round(statistics.pstdev(ms), 1),
                         'cpu_util': round(statistics.mean(r['cpu_util'] for r in runs), 3),
                         'dcu_util': round(statistics.mean(r['dcu_util'] for r in runs), 3),
                         'fp_stretch': round(statistics.mean(r.get('fp_mean_stretch', 1) for r in runs), 2),
                         'adapter_op_share': round(statistics.mean(r['adapter_op_share'] for r in runs), 3),
                         'per_seed': ms})
        base = rows[0]['makespan_mean']
        for r in rows:
            r['vs_fifo_bestfit'] = round(r['makespan_mean'] / base - 1, 3)
        results[name] = {'workload': asdict(wl), 'rows': rows}
        print(f'\n### {name}  (fifo + best_fit = {base:.0f} s)')
        print('| policy | placement | makespan (mean±sd) | vs baseline | CPU util | DCU util | FP stretch | adapter share |')
        print('|---|---|---|---|---|---|---|---|')
        for r in rows:
            print(f"| {r['policy']} | {r['placement']} | {r['makespan_mean']:.0f}±{r['makespan_sd']:.0f} | "
                  f"{r['vs_fifo_bestfit']:+.1%} | {r['cpu_util']:.2f} | {r['dcu_util']:.2f} | "
                  f"{r['fp_stretch']:.2f} | {r['adapter_op_share']:.2f} |")
        sys.stdout.flush()
    (OUT / 'sweep2.json').write_text(json.dumps({'model': asdict(model), 'allocation': [NODE, NODE],
                                                 'jitter': jitter, 'seeds': list(seeds),
                                                 'scenarios': results}, indent=2, default=str))


if __name__ == '__main__':
    main()
