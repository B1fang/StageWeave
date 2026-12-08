"""P7: DP-GEN workflow simulator on the real StageWeave engine.

The engine, policies, NodeLedger (gang placement + non-uniform relayout) and
DependencyManager/DynamicGraph are the production code; only time and
execution are virtual (``taskbridge.simulation``).  Task durations come from
a cost model calibrated on P6 job 1376489 (Sugon, two nodes); the adapter's
control operations (make/capture/select/post) are serial Python processes
that block the scheduling loop, as they do in ``integration_p6.py``.

Workflow per iteration (as in P6):
  train scope (M Tasks, 1 DCU)  ->  md.system<s> (T Tasks, 1 DCU each)
  -> [adapter Select for System s]  ->  fp.system<s> (K MPI Tasks, R ranks)
  -> post_fp -> next iteration
"""
from __future__ import annotations

import json
import math
import random
import tempfile
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from taskbridge.model import NodeCapacity, Resources, TaskSpec
from taskbridge.scheduling import (EMAPredictor, Estimate, NodeLedger, Plan, Policy, Choice,
                                   Scheduler, make_policy, register_policy)
from taskbridge.simulation import RateSimRuntime, SimRuntime, VirtualClock
from taskbridge.state import DependencyManager, DynamicGraph


# --------------------------------------------------------------------------- model
@dataclass
class CostModel:
    """Seconds; defaults calibrated on P6 job 1376489 (see p7 README)."""
    train_s: float = 76.5            # 200 steps, container start dominated
    md_s: float = 55.0               # 500 steps, flat in 16..54 atoms (start dominated)
    md_per_atom: float = 0.0         # extra seconds per atom (0 = flat, as measured)
    fp_ref_s: float = 6.0            # Si16, 8 ranks, one node
    fp_ref_atoms: int = 16
    fp_exp: float = 2.08             # fitted on Si16/32/54: 6 s / 22 s / 75 s
    fp_serial: float = 0.10          # Amdahl serial fraction (Si16 np4 vs np8)
    cross_node: float = 1.25         # ob1/TCP penalty when ranks span nodes
    op_s: float = 4.7                # one adapter control operation
    jitter: float = 0.0              # lognormal sigma on every duration
    train_cpus: int = 8
    train_mem: int = 24576
    md_cpus: int = 4
    md_mem: int = 16384
    fp_mem_per_rank: int = 2048

    def amdahl(self, ranks):
        return self.fp_serial + (1 - self.fp_serial) / max(1, ranks)

    def fp_seconds(self, atoms, ranks, nodes=1):
        base = self.fp_ref_s * (atoms / self.fp_ref_atoms) ** self.fp_exp
        return base * self.amdahl(ranks) / self.amdahl(8) * (self.cross_node if nodes > 1 else 1.0)

    def md_seconds(self, atoms):
        return self.md_s + self.md_per_atom * atoms


@dataclass
class Workload:
    systems: list = field(default_factory=lambda: [16, 32, 54])   # atoms per System
    temps: int = 2                    # MD Tasks per System
    models: int = 2                   # Train Tasks
    fp_per_system: int = 2            # FP Tasks per System (fp_task_max)
    fp_ranks: object = 8              # int or {atoms: ranks}
    iterations: int = 2

    def ranks(self, atoms):
        if isinstance(self.fp_ranks, dict):
            return int(self.fp_ranks.get(atoms, self.fp_ranks.get('default', 8)))
        return int(self.fp_ranks)


@dataclass
class Allocation:
    nodes: list = field(default_factory=lambda: [(24, 92160, 2), (24, 92160, 2)])  # (cpus, mem MiB, dcus)


# --------------------------------------------------------------------------- policies
class OraclePredictor:
    """Exact single-node durations from the cost model (no learning error)."""

    def __init__(self, cost: CostModel, model=None):
        self.cost = cost
        self.model = model

    def predict(self, task):
        a = task.attrs
        if self.model is not None:       # alone time (interference unknown to the predictor)
            s = self.model.work(task, None)
        elif a['kind'] == 'train':
            s = self.cost.train_s
        elif a['kind'] == 'md':
            s = self.cost.md_seconds(a['atoms'])
        else:
            s = self.cost.fp_seconds(a['atoms'], a['cpus'])
        return Estimate(s, 'oracle', 1, False)

    def observe(self, task, actual, predicted):
        return {}


@register_policy('critical_path')
class CriticalPathPolicy(Policy):
    """Prototype under test (hypothesis H1): rank by upward rank
    ``eta(task) + attrs.downstream_s`` (longest remaining path first), where
    ``downstream_s`` is the adapter's estimate of the work the Task's scope
    unlocks (e.g. the FP of its System, unknown to the engine until Select).
    Ranked first-fit.  Generic: reads only ``attrs`` and the predictor."""
    name = 'critical_path'

    def __init__(self, predictor=None, **_):
        super().__init__(predictor)

    def plan(self, ready, ctx):
        rows = []
        for pos, task in enumerate(ready):
            est = self.estimate(task)
            eta = est.seconds if est is not None else 1.0
            down = float((task.attrs or {}).get('downstream_s', 0.0))
            rows.append((eta + down, pos, Choice(task, eta + down, est, {'eta': eta, 'downstream_s': down})))
        rows.sort(key=lambda r: (-r[0], r[1]))
        ranked = [r[2] for r in rows]
        return Plan(ranked, ranked)


# --------------------------------------------------------------------------- workflow
def _task(tid, scope, attrs, **topology):
    return TaskSpec(tid, scope, 'true', '/sim', 'o', 'e', {}, attrs=attrs, **topology)


def _request(cost):
    def request(task):
        a = task.attrs
        if a['kind'] == 'train':
            return Resources(cost.train_cpus, cost.train_mem, 1)
        if a['kind'] == 'md':
            return Resources(cost.md_cpus, cost.md_mem, 1)
        raise ValueError('FP Tasks carry explicit MPI topology')
    return request


def run_case(workload: Workload, alloc: Allocation, cost: CostModel, policy: str, *,
             relayout=False, predictor='ema', downstream_hint=True, seed=0, journal_dir=None,
             model=None, placement='best_fit'):
    """``model`` (e.g. exclusive_model.ExclusiveModel) switches to the rate-based
    runtime with co-location slowdown; ``placement`` names a registered
    node-placement strategy."""
    rng = random.Random(seed)
    jitter = {}

    def noise(key):
        if cost.jitter <= 0:
            return 1.0
        if key not in jitter:
            jitter[key] = math.exp(rng.gauss(0, cost.jitter))
        return jitter[key]

    def duration(task, placement):
        a = task.attrs
        if a['kind'] == 'train':
            s = cost.train_s
        elif a['kind'] == 'md':
            s = cost.md_seconds(a['atoms'])
        else:
            nodes = len(getattr(placement, 'resources_by_node', {}) or {1: 0})
            s = cost.fp_seconds(a['atoms'], a['cpus'], nodes)
        return s * noise(task.id)

    tmp = tempfile.TemporaryDirectory()
    root = Path(journal_dir or tmp.name)
    root.mkdir(parents=True, exist_ok=True)
    clock = VirtualClock(0.0)
    manager = DependencyManager(root / 'manager.sqlite')
    graph = DynamicGraph(manager)
    if model is not None:
        cost = replace(cost, train_cpus=model.train_cpus, train_mem=model.train_mem, md_cpus=model.md_cpus,
                       md_mem=model.md_mem, fp_mem_per_rank=model.fp_mem_per_rank, train_s=model.train_s,
                       md_s=model.md_s, md_per_atom=0.0)
    ledger = NodeLedger([NodeCapacity(f'n{i}', Resources(*n)) for i, n in enumerate(alloc.nodes)], _request(cost),
                        placement=placement)
    if model is None:
        runtime = SimRuntime(clock, duration)
    else:
        runtime = RateSimRuntime(clock, lambda t, p: model.work(t, p) * noise(t.id), model.slowdown)
    fp_alone = (lambda a, r: model.fp_alone(a, r)) if model is not None else cost.fp_seconds
    pred = OraclePredictor(cost, model) if predictor == 'oracle' else EMAPredictor(None, None, online=True)
    sched = Scheduler(manager, runtime, ledger, make_policy(policy, predictor=pred), lambda t: True,
                      root / 'lifecycle.jsonl', graph=graph, clock=clock)
    ops = []

    def op(name, it, n=1):
        start = clock(); clock.sleep(n * cost.op_s); ops.append((name, it, start, clock()))

    n_sys = len(workload.systems)
    iter_spans = []
    for it in range(workload.iterations):
        it_start = clock()
        op('make_train+capture_train', it, 2)
        for m in range(workload.models):
            manager.submit_task(_task(f'iter{it}.train.{m:03d}', f'iter{it}.train',
                                      {'kind': 'train', 'cpus': cost.train_cpus, 'dcus': 1, 'work': 200.0}))
        manager.seal_scope(f'iter{it}.train')
        for s in range(n_sys):
            graph.declare_future_scope(f'iter{it}.md.system{s}', [f'iter{it}.train'], 'md')
        for s in range(n_sys):
            graph.declare_future_scope(f'iter{it}.fp.system{s}', [f'iter{it}.md.system{s}'], 'fp')
        train_released, md_released = False, set()
        while True:
            sched.tick(); graph.refresh()
            done = {sub for _, kind, sub in manager.events_after() if kind == 'scope_completed'}
            acted = False
            if not train_released and f'iter{it}.train' in done:
                train_released = acted = True
                op('post_train+make_md+capture_md', it, 3)
                for s, atoms in enumerate(workload.systems):
                    down = fp_alone(atoms, workload.ranks(atoms)) if downstream_hint else 0.0
                    tasks = [_task(f'iter{it}.md.task.{s:03d}.{t:06d}', f'iter{it}.md.system{s}',
                                   {'kind': 'md', 'cpus': cost.md_cpus, 'dcus': 1, 'group': f'system{s}',
                                    'atoms': atoms, 'steps': 500, 'work': float(atoms * 500),
                                    'downstream_s': down})
                             for t in range(workload.temps)]
                    graph.expand_scope(f'iter{it}.md.system{s}', tasks); graph.seal_scope(f'iter{it}.md.system{s}')
            completed = sorted(int(x.rsplit('system', 1)[1]) for x in done
                               if x.startswith(f'iter{it}.md.system'))
            for s in completed:
                if s in md_released:
                    continue
                md_released.add(s); acted = True
                op(f'select+capture_fp.s{s}', it, 2)
                atoms = workload.systems[s]; r = workload.ranks(atoms)
                fps = [_task(f'iter{it}.fp.task.{s:03d}.{k:06d}', f'iter{it}.fp.system{s}',
                             {'kind': 'fp', 'cpus': r, 'dcus': 0, 'group': f'system{s}', 'atoms': atoms,
                              'work': float(atoms ** 3), 'interference': 'cpu_memory'},
                             nodes=1, ranks_per_node=r, cpus_per_rank=1,
                             memory_per_node_mib=r * cost.fp_mem_per_rank, launcher='srun', distributed=True,
                             execution_mode='mpi', placement_policy='remap', total_ranks=r,
                             relayout='free' if relayout else 'fixed')
                       for k in range(workload.fp_per_system)]
                graph.expand_scope(f'iter{it}.fp.system{s}', fps); graph.seal_scope(f'iter{it}.fp.system{s}')
            if (train_released and len(md_released) == n_sys and not sched.active
                    and not manager.ready_tasks()):
                break
            if acted:
                continue
            if not runtime.advance():
                if manager.ready_tasks():
                    raise RuntimeError(f'{policy}: Ready Tasks never fit (deadlock) at t={clock()}')
                raise RuntimeError(f'{policy}: workflow stalled at t={clock()}')
        op('post_fp', it, 1)
        iter_spans.append(clock() - it_start)
    makespan = clock()
    manager.db.close(); tmp.cleanup()
    out = summarize(runtime.records, ops, makespan, iter_spans, alloc, policy, relayout, predictor)
    out['placement'] = placement
    fps = [r for r in runtime.records if r['attrs']['kind'] == 'fp' and 'alone_s' in r]
    if fps:
        out['fp_mean_stretch'] = round(sum(r['seconds'] / r['alone_s'] for r in fps) / len(fps), 3)
    return out


def summarize(records, ops, makespan, iter_spans, alloc, policy, relayout, predictor):
    cap_cpu = sum(n[0] for n in alloc.nodes); cap_dcu = sum(n[2] for n in alloc.nodes)
    cpu_s = sum(r['seconds'] * sum(p[0] for p in r['placement'].values()) for r in records)
    dcu_s = sum(r['seconds'] * sum(p[2] for p in r['placement'].values()) for r in records)
    fps = [r for r in records if r['attrs']['kind'] == 'fp']
    split = [r for r in fps if len(r['placement']) > 1]
    op_s = sum(e - s for _, _, s, e in ops)
    return {'policy': policy, 'relayout': relayout, 'predictor': predictor,
            'makespan_s': round(makespan, 1), 'iteration_s': [round(x, 1) for x in iter_spans],
            'cpu_util': round(cpu_s / (cap_cpu * makespan), 3), 'dcu_util': round(dcu_s / (cap_dcu * makespan), 3),
            'adapter_op_s': round(op_s, 1), 'adapter_op_share': round(op_s / makespan, 3),
            'fp_tasks': len(fps), 'fp_split': len(split), 'tasks': len(records)}


def timeline(records):
    return [{k: r[k] for k in ('task_id', 'start', 'end', 'placement')} for r in sorted(records, key=lambda r: r['start'])]


if __name__ == '__main__':
    import sys
    cost = CostModel()
    out = []
    for pol, rel in [('fifo', False), ('joint', True)]:
        out.append(run_case(Workload(), Allocation(), cost, pol, relayout=rel))
    print(json.dumps(out, indent=2))
