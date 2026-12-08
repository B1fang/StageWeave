"""Cost and interference model for exclusive Sugon nodes (P7 calibration).

Sources (all on exclusively allocated nodes):
  * FP alone: job 1377068 (Si32..Si128 x 8/16/32 ranks), 64 ranks from 1377735
  * FP-FP interference: jobs 1377476/1377735 -- per-FP slowdown is roughly
    linear in the number of *other FPs on the same node*, nearly independent
    of their width and of NFS vs tmpfs: 1 + 0.32 * others
  * FP-MD: one FP with 8 MDs +3%; one MD with 7 FPs +13%; MDs do not slow
    each other (8 concurrent MDs ~ 1 alone)
  * MD alone ~55 s (container + model load ~45 s); Train as P6 (76.5 s)
  * cross-node FP split: +5% (Si96 16/32 ranks, vader)

Also registers the placement strategy ``interference_aware`` (generic: it
balances the number of running Tasks of the same ``attrs.interference`` class
per node, then keeps the most free CPU share).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from taskbridge.scheduling import register_placement
from taskbridge.scheduling.placement import _residual

FP_TABLE = {  # (atoms, ranks) -> seconds, single FP on an exclusive node
    (32, 8): 11.39, (32, 16): 7.48, (32, 32): 6.33,
    (54, 8): 31.01, (54, 16): 18.15, (54, 32): 14.44,
    (64, 8): 57.05, (64, 16): 36.27, (64, 32): 24.05,
    (96, 8): 142.72, (96, 16): 91.65, (96, 32): 64.21,
    (128, 8): 328.02, (128, 16): 185.22, (128, 32): 133.05,
}


@dataclass
class ExclusiveModel:
    train_s: float = 76.5
    md_s: float = 55.0
    fp_fp: float = 0.32          # slope beyond the measured range (per other FP)
    # measured per-FP slowdown vs number of concurrent FPs on the node (16-rank Si96;
    # 4x32 ranks gave 2.28, 2x64 1.39 -- width matters little)
    fp_curve: dict = field(default_factory=lambda: {1: 1.0, 2: 1.30, 3: 1.73, 4: 2.18, 6: 2.57, 8: 3.23})
    fp_md: float = 0.004         # FP slowdown per MD/Train on a shared node (+3% for 8)
    md_fp: float = 0.018         # MD/Train slowdown per FP on a shared node (+13% for 7)
    split_penalty: float = 1.05
    train_cpus: int = 8
    train_mem: int = 24576
    md_cpus: int = 4
    md_mem: int = 16384
    fp_mem_per_rank: int = 3072

    def fp_alone(self, atoms, ranks, nodes=1):
        ranks = min(max(int(ranks), 8), 32)                 # 64 ranks ~ 32 (65.6 vs 64.2 s)
        rs = sorted({r for _, r in FP_TABLE})
        lo = max(r for r in rs if r <= ranks); hi = min(r for r in rs if r >= ranks)
        def at(r):
            pts = sorted((a, t) for (a, rr), t in FP_TABLE.items() if rr == r)
            if atoms <= pts[0][0]:
                (a0, t0), (a1, t1) = pts[0], pts[1]
            elif atoms >= pts[-1][0]:
                (a0, t0), (a1, t1) = pts[-2], pts[-1]
            else:
                (a0, t0), (a1, t1) = next((p, q) for p, q in zip(pts, pts[1:]) if p[0] <= atoms <= q[0])
            x = (math.log(atoms) - math.log(a0)) / (math.log(a1) - math.log(a0))
            return math.exp(math.log(t0) + x * (math.log(t1) - math.log(t0)))
        t = at(lo) if lo == hi else math.exp(
            math.log(at(lo)) + (math.log(ranks) - math.log(lo)) / (math.log(hi) - math.log(lo))
            * (math.log(at(hi)) - math.log(at(lo))))
        return t * (self.split_penalty if nodes > 1 else 1.0)

    def fp_factor(self, n):
        pts = sorted(self.fp_curve.items())
        if n >= pts[-1][0]:
            return pts[-1][1] + self.fp_fp * (n - pts[-1][0])
        for (a, fa), (b, fb) in zip(pts, pts[1:]):
            if a <= n <= b:
                return fa + (fb - fa) * (n - a) / (b - a)
        return 1.0

    def work(self, task, placement):
        a = task.attrs
        if a['kind'] == 'train':
            return self.train_s
        if a['kind'] == 'md':
            return self.md_s
        nodes = len(getattr(placement, 'resources_by_node', {}) or {0: 0})
        return self.fp_alone(a['atoms'], a['cpus'], nodes)

    def slowdown(self, task, placement, others):
        mine = set(getattr(placement, 'resources_by_node', {}))
        worst = 1.0
        for node in mine:
            fp = sum(1 for t, p in others if node in p.resources_by_node and t.attrs['kind'] == 'fp')
            dev = sum(1 for t, p in others if node in p.resources_by_node and t.attrs['kind'] != 'fp')
            if task.attrs['kind'] == 'fp':
                s = self.fp_factor(fp + 1) + self.fp_md * dev
            else:
                s = 1.0 + self.md_fp * fp
            worst = max(worst, s)
        return worst


@register_placement('interference_aware')
def interference_aware(candidates, ctx):
    """Fewest nodes; then fewest running Tasks of this Task's ``attrs.interference``
    class on the most loaded chosen node; then the largest free CPU share.
    Tasks without the attribute fall back to best fit (packing), so DCU Tasks
    fill the gaps left next to CPU-heavy Tasks."""
    cls = (getattr(ctx.task, 'attrs', None) or {}).get('interference')

    def same_class_load(node):
        return sum(1 for tid, p in ctx.running.items() if node in p.resources_by_node
                   and (getattr((ctx.running_tasks or {}).get(tid), 'attrs', None) or {}).get('interference') == cls)

    def score(item):
        combo = item[0]
        res = _residual(item, ctx)
        order = tuple(ctx.order.index(n) for n in combo)
        if cls is None:
            return (len(combo), 0, sum(x.cpus for x in res), order)
        load = max(same_class_load(n) for n in combo)
        share = min(x.cpus / max(ctx.capacity[n].cpus, 1) for x, n in zip(res, combo))
        return (len(combo), load, -share, order)
    return min(candidates, key=score)
