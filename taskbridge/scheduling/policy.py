"""Pluggable scheduling policies.

A policy only decides *which Ready Tasks to try, in which order*.  It never
changes dependencies, launches Steps, touches the database or interprets the
application: everything it may know arrives through :class:`PolicyContext`
(generic DAG structure, ledger view) and ``TaskSpec.attrs``.

The engine admits the returned :class:`Choice` list in order, each through
the ledger; a choice that does not fit at admission time is skipped.

Register new policies with :func:`register_policy` and build them from a
configuration with :func:`make_policy`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from ..model.resources import Resources


@dataclass
class Choice:
    task: Any
    score: float = 0.0
    estimate: Any = None
    reason: dict = field(default_factory=dict)


@dataclass
class Plan:
    choices: list            # admission order
    ranked: list = None      # full ranking for the journal (defaults to choices)
    skipped: list = field(default_factory=list)  # [{'task_id', 'reason'}]


@dataclass
class PolicyContext:
    """Read-only, application-agnostic view handed to a policy each epoch."""
    epoch: int
    tasks: list                     # [{'id','scope','state','attempt'}] registration order
    scopes: dict                    # scope -> {'depends_on': [...], 'state': str, 'dependents': [...]}
    free: Resources                 # aggregate free vector
    capacity: Resources
    request_total: Callable[[Any], Resources]

    def remaining_in_scope(self, scope):
        return sum(1 for t in self.tasks if t['scope'] == scope and t['state'] != 'succeeded')

    def depth(self, scope, _seen=None):
        """Longest dependency chain above ``scope`` in the declared scope DAG."""
        info = self.scopes.get(scope)
        if not info or not info['depends_on']:
            return 0
        _seen = (_seen or set()) | {scope}
        parents = [d for d in info['depends_on'] if d not in _seen]
        return 1 + max(self.depth(d, _seen) for d in parents) if parents else 0


class Policy:
    """Base policy: registration (FIFO) order, optional ETA annotation."""
    name = 'base'

    def __init__(self, predictor=None):
        self.predictor = predictor
        self.last_estimates = {}

    def estimate(self, task):
        return self.predictor.predict(task) if self.predictor else None

    def plan(self, ready, ctx: PolicyContext) -> Plan:
        raise NotImplementedError

    def observe(self, task, actual_s, choice):
        if self.predictor and choice is not None and choice.estimate is not None:
            self.predictor.observe(task, actual_s, choice.estimate)


_REGISTRY: dict[str, Callable[..., Policy]] = {}


def register_policy(name):
    def deco(factory):
        _REGISTRY[name] = factory
        return factory
    return deco


def available_policies():
    return sorted(_REGISTRY)


def make_policy(spec, **deps) -> Policy:
    """Build a policy from ``'name'`` or ``{'name': ..., 'params': {...}}``.

    ``deps`` (for example ``predictor=``) are passed to factories that accept
    them; ``params`` are policy tuning knobs.
    """
    if isinstance(spec, Policy):
        return spec
    if isinstance(spec, str):
        name, params = spec, {}
    else:
        name, params = spec['name'], dict(spec.get('params', {}))
    if name not in _REGISTRY:
        raise ValueError(f'unknown policy {name!r}; available: {available_policies()}')
    return _REGISTRY[name](**deps, **params)


@register_policy('fifo')
class FIFOPolicy(Policy):
    """Registration order; the ledger skips Tasks that do not fit (first-fit)."""
    name = 'fifo'

    def __init__(self, predictor=None, **_):
        super().__init__(predictor)

    def plan(self, ready, ctx):
        choices = []
        for task in ready:
            est = self.estimate(task)
            choices.append(Choice(task, 0.0, est, {'rule': 'registration_order'}))
        return Plan(choices)


@register_policy('lpt')
class LPTPolicy(Policy):
    """Longest predicted processing time first; ties keep registration order."""
    name = 'lpt'

    def __init__(self, predictor=None, **_):
        if predictor is None:
            raise ValueError('lpt policy requires a predictor')
        super().__init__(predictor)

    def plan(self, ready, ctx):
        scored = []
        for position, task in enumerate(ready):
            est = self.predictor.predict(task)
            scored.append((est.seconds, position, Choice(task, est.seconds, est, {'rule': 'lpt'})))
        # Registration order (position) is the tie-break; IDs are never used.
        scored.sort(key=lambda x: (-x[0], x[1]))
        self.last_estimates = {c.task.id: c.estimate for _, _, c in scored}
        return Plan([c for _, _, c in scored])


class ResourcePacking:
    """Select a resource-feasible subset maximizing summed priority + packing.

    Exact branch-and-bound over the first ``exact_limit`` ranked candidates
    (all of them when ``None``, the P3-C behaviour), then first-fit for the
    rest in rank order.  The limit bounds the cost for large Ready queues of
    small CPU Tasks, where the number of feasible subsets explodes.  Ties are
    broken by Ready rank only, never by Task ID or search order.
    """

    def __init__(self, request, tie_tolerance=1e-9, exact_limit=None):
        self.request = request
        self.tie_tolerance = float(tie_tolerance)
        self.exact_limit = None if exact_limit is None else int(exact_limit)

    @staticmethod
    def _ready_rank_key(indices):
        return tuple(indices)

    def _select_indices(self, ranked, free, include_first=False):
        best = None
        n = len(ranked)
        cap = asdict(free)
        requests = [asdict(self.request(x['task'])) for x in ranked]

        def better(value, ranks):
            if best is None or value > best['value'] + self.tie_tolerance:
                return True
            if abs(value - best['value']) <= self.tie_tolerance:
                return self._ready_rank_key(ranks) < self._ready_rank_key(best['ranks'])
            return False

        def rec(i, chosen, used, score):
            nonlocal best
            if i == n:
                util = sum(used[k] / max(cap[k], 1) for k in ('cpus', 'memory_mib', 'dcus'))
                value = score + .1 * util + .001 * len(chosen)
                if better(value, chosen):
                    best = {'value': value, 'ranks': chosen, 'util': util}
                return
            for include in ((True, False) if include_first else (False, True)):
                if not include:
                    rec(i + 1, chosen, used, score)
                    continue
                r = requests[i]
                if all(used[k] + r[k] <= cap[k] for k in r):
                    rec(i + 1, chosen + (i,), {k: used[k] + r[k] for k in r}, score + ranked[i]['score'])
        rec(0, (), {'cpus': 0, 'memory_mib': 0, 'dcus': 0}, 0.)
        return best['ranks'] if best else ()

    def select(self, ranked, free):
        head = ranked if self.exact_limit is None else ranked[:self.exact_limit]
        chosen = set(self._select_indices(head, free))
        remaining = asdict(free)
        for i in chosen:
            r = asdict(self.request(ranked[i]['task']))
            remaining = {k: remaining[k] - r[k] for k in remaining}
        for i in range(len(head), len(ranked)):
            r = asdict(self.request(ranked[i]['task']))
            if all(r[k] <= remaining[k] for k in r):
                chosen.add(i)
                remaining = {k: remaining[k] - r[k] for k in remaining}
        return [x for i, x in enumerate(ranked) if i in chosen]


@register_policy('dag_priority')
class DAGPriorityPolicy(Policy):
    """Application-agnostic dependency/ETA-aware priority.

    score = w_depth * depth(scope)            (drain deeper pipeline stages first)
          + w_unlock * [completing this Task finishes a scope that a declared
                        future scope is waiting on]
          + w_tail / max(eta, 1)              (short tasks slightly earlier)
          + attrs.priority                    (application hint, optional)

    Only the generic scope DAG (DynamicGraph future scopes) and ``attrs`` are
    used; Task IDs are never parsed.  ``packing=True`` selects the admitted
    set with :class:`ResourcePacking`; otherwise ranked first-fit.
    """
    name = 'dag_priority'

    def __init__(self, predictor=None, packing=False, w_depth=10.0, w_unlock=9.0,
                 w_tail=8.0, exact_limit=14, **_):
        super().__init__(predictor)
        self.packing = bool(packing)
        self.w_depth, self.w_unlock, self.w_tail = float(w_depth), float(w_unlock), float(w_tail)
        self.exact_limit = int(exact_limit)

    def rank(self, ready, ctx):
        rows = []
        for position, task in enumerate(ready):
            est = self.estimate(task)
            seconds = est.seconds if est is not None else 1.0
            depth = ctx.depth(task.scope)
            info = ctx.scopes.get(task.scope, {})
            waiting = [d for d in info.get('dependents', [])
                       if ctx.scopes.get(d, {}).get('state') == 'declared']
            remaining = ctx.remaining_in_scope(task.scope)
            unlocks = bool(waiting) and remaining <= 1
            hint = float((task.attrs or {}).get('priority', 0.0))
            tail = self.w_tail / max(seconds, 1.0)
            score = self.w_depth * depth + (self.w_unlock if unlocks else 0.0) + tail + hint
            reason = {'depth': depth, 'unlocks': unlocks, 'remaining_in_scope': remaining,
                      'tail_term': tail, 'hint': hint}
            rows.append((score, seconds, position, Choice(task, score, est, reason)))
        rows.sort(key=lambda x: (-x[0], -x[1], x[2]))
        ranked = [r[3] for r in rows]
        self.last_estimates = {c.task.id: c.estimate for c in ranked}
        return ranked

    def plan(self, ready, ctx):
        ranked = self.rank(ready, ctx)
        if not self.packing:
            return Plan(ranked, ranked)
        packer = ResourcePacking(ctx.request_total, exact_limit=self.exact_limit)
        rows = [{'task': c.task, 'score': c.score, 'choice': c} for c in ranked]
        chosen = {id(x['choice']) for x in packer.select(rows, ctx.free)}
        selected = [c for c in ranked if id(c) in chosen]
        skipped = [{'task_id': c.task.id, 'reason': 'packing_or_priority'}
                   for c in ranked if id(c) not in chosen]
        return Plan(selected, ranked, skipped)


@register_policy('joint')
def _joint(predictor=None, **params):
    """DAG priority + resource packing (the generic successor of P3-C Joint)."""
    params.setdefault('packing', True)
    return DAGPriorityPolicy(predictor=predictor, **params)


class RankedPolicy(Policy):
    """Adapter for any ``rank(ready, all_tasks)`` priority object (e.g. the
    legacy DP-GEN JointPriority), with optional packing."""
    name = 'ranked'

    def __init__(self, priority, predictor=None, packing=True, exact_limit=None):
        super().__init__(predictor)
        self.priority = priority
        self.packing = packing
        self.exact_limit = exact_limit

    def plan(self, ready, ctx):
        rows = self.priority.rank(ready, ctx.tasks)
        ranked = [Choice(x['task'], x['score'], x['estimate'], x['reason']) for x in rows]
        self.last_estimates = {c.task.id: c.estimate for c in ranked}
        if not self.packing:
            return Plan(ranked, ranked)
        packer = ResourcePacking(ctx.request_total, exact_limit=self.exact_limit)
        packed = [{'task': c.task, 'score': c.score, 'choice': c} for c in ranked]
        chosen = {id(x['choice']) for x in packer.select(packed, ctx.free)}
        return Plan([c for c in ranked if id(c) in chosen], ranked,
                    [{'task_id': c.task.id, 'reason': 'packing_or_priority'}
                     for c in ranked if id(c) not in chosen])
