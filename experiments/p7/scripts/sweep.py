"""P7 scenario sweep: where do policies differ, and why?

Every scenario runs every policy variant over several duration-noise seeds
on the real engine (virtual time).  Output: results/sweep.json and a
markdown table on stdout.
"""
from __future__ import annotations

import json
import statistics
import sys
from dataclasses import asdict, replace
from pathlib import Path

from dpgen_sim import Allocation, CostModel, Workload, run_case

OUT = Path(__file__).resolve().parents[1] / 'results'

NODE = lambda cpus, dcus: (cpus, cpus * 3888, dcus)   # partition limit: 3888 MiB per CPU

SCENARIOS = {
    # calibrated P6 toy: 3 Systems, 4 DCUs, ample CPU
    'A_toy': (Workload(), Allocation([NODE(24, 2)] * 2)),
    # more, more heterogeneous Systems; FP ranks grow with size; DCU-scarce
    'B_hetero': (Workload(systems=[16, 32, 54, 64, 96, 128], temps=2, fp_per_system=3,
                          fp_ranks={16: 8, 32: 8, 54: 8, 64: 16, 96: 16, 128: 16}),
                 Allocation([NODE(32, 2)] * 2)),
    # same workload, CPU-tight nodes: 16-rank FPs rarely fit on one node next to MD
    'C_cpu_tight': (Workload(systems=[16, 32, 54, 64, 96, 128], temps=2, fp_per_system=3,
                             fp_ranks={16: 8, 32: 8, 54: 8, 64: 16, 96: 16, 128: 16}),
                    Allocation([NODE(24, 2)] * 2)),
    # DCU-rich: all MD in one wave, contention moves to FP CPUs
    'D_dcu_rich': (Workload(systems=[16, 32, 54, 64, 96, 128], temps=2, fp_per_system=3,
                            fp_ranks={16: 8, 32: 8, 54: 8, 64: 16, 96: 16, 128: 16}),
                   Allocation([NODE(32, 8)] * 2)),
    # FP-dominated production-like: 24-rank FPs, many candidates
    'E_fp_heavy': (Workload(systems=[32, 54, 64, 96, 128, 128], temps=3, fp_per_system=4,
                            fp_ranks={32: 8, 54: 16, 64: 16, 96: 24, 128: 24}),
                   Allocation([NODE(32, 2)] * 2)),
}

VARIANTS = [('fifo', False, 'ema'), ('lpt', False, 'oracle'), ('dag_priority', False, 'oracle'),
            ('joint', False, 'oracle'), ('joint', True, 'oracle'),
            ('critical_path', False, 'oracle'), ('critical_path', True, 'oracle'),
            ('critical_path', True, 'ema')]


def main(seeds=(0, 1, 2, 3, 4), jitter=0.15):
    OUT.mkdir(parents=True, exist_ok=True)
    cost = replace(CostModel(), jitter=jitter)
    results = {}
    for name, (wl, alloc) in SCENARIOS.items():
        rows = []
        for policy, relayout, pred in VARIANTS:
            runs = [run_case(wl, alloc, cost, policy, relayout=relayout, predictor=pred, seed=s) for s in seeds]
            ms = [r['makespan_s'] for r in runs]
            rows.append({'policy': policy, 'relayout': relayout, 'predictor': pred,
                         'makespan_mean': round(statistics.mean(ms), 1),
                         'makespan_sd': round(statistics.pstdev(ms), 1),
                         'cpu_util': round(statistics.mean(r['cpu_util'] for r in runs), 3),
                         'dcu_util': round(statistics.mean(r['dcu_util'] for r in runs), 3),
                         'fp_split': round(statistics.mean(r['fp_split'] for r in runs), 1),
                         'adapter_op_share': round(statistics.mean(r['adapter_op_share'] for r in runs), 3),
                         'per_seed': ms})
        base = rows[0]['makespan_mean']
        for r in rows:
            r['vs_fifo'] = round(r['makespan_mean'] / base - 1, 3)
        results[name] = {'workload': asdict(wl), 'allocation': asdict(alloc), 'rows': rows}
        print(f'\n### {name}  (fifo = {base:.0f} s)')
        print('| policy | relayout | pred | makespan (mean±sd) | vs fifo | CPU util | DCU util | FP split |')
        print('|---|---|---|---|---|---|---|---|')
        for r in rows:
            print(f"| {r['policy']} | {r['relayout']} | {r['predictor']} | {r['makespan_mean']:.0f}±{r['makespan_sd']:.0f} "
                  f"| {r['vs_fifo']:+.1%} | {r['cpu_util']:.2f} | {r['dcu_util']:.2f} | {r['fp_split']} |")
        sys.stdout.flush()
    (OUT / 'sweep.json').write_text(json.dumps({'cost_model': asdict(cost), 'seeds': list(seeds),
                                                'scenarios': results}, indent=2, default=str))


if __name__ == '__main__':
    main()
