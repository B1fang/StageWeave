"""Per-node resource ledger with gang placement and non-uniform splitting.

Also translates a TaskSpec's explicit topology into a PlacementRequest.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from itertools import combinations
from typing import Any, Callable

from ..model.placement import Placement, PlacementRequest
from ..model.resources import Resources


@dataclass(frozen=True)
class PlacementContext:
    """What a placement strategy may look at when choosing among the
    feasible placements of one Task."""
    task_id: str
    task: Any                       # TaskSpec or None (ledger-level callers)
    request: PlacementRequest
    free: dict                      # node -> free Resources (before this Task)
    capacity: dict                  # node -> capacity Resources
    running: dict                   # task_id -> Placement of running Tasks
    order: list                     # deterministic node order
    running_tasks: dict = None      # task_id -> TaskSpec (when the ledger knows it)


_PLACEMENTS: dict[str, Callable] = {}


def register_placement(name):
    """Register ``strategy(candidates, ctx) -> (combo, allocation)``; the
    candidates are every feasible ``(combo, {node: Resources})``.  Strategies
    must be deterministic (the engine re-reserves to launch)."""
    def deco(fn):
        _PLACEMENTS[name] = fn
        return fn
    return deco


def available_placements():
    return sorted(_PLACEMENTS)


def _residual(item, ctx):
    combo, allocation = item
    return [Resources(ctx.free[n].cpus - allocation[n].cpus,
                      ctx.free[n].memory_mib - allocation[n].memory_mib,
                      ctx.free[n].dcus - allocation[n].dcus) for n in combo]


@register_placement('best_fit')
def best_fit(candidates, ctx):
    """Fewest nodes, then smallest residual (packs Tasks together)."""
    def score(item):
        res = _residual(item, ctx)
        return (len(item[0]), sum(x.cpus for x in res), sum(x.memory_mib for x in res),
                sum(x.dcus for x in res), tuple(ctx.order.index(n) for n in item[0]))
    return min(candidates, key=score)


@register_placement('spread')
def spread(candidates, ctx):
    """Fewest nodes, then the largest remaining free CPU share on the
    chosen nodes (keeps load balanced; limits co-location interference)."""
    def score(item):
        res = _residual(item, ctx)
        share = min(x.cpus / max(ctx.capacity[n].cpus, 1) for x, n in zip(res, item[0]))
        return (len(item[0]), -share, -sum(x.cpus for x in res),
                tuple(ctx.order.index(n) for n in item[0]))
    return min(candidates, key=score)


class NodeResourceManager:
    """Atomic per-node resource ledger with gang reservation semantics.

    The choice among feasible placements is a pluggable strategy
    (:func:`register_placement`); ``best_fit`` is the historical default.
    """

    def __init__(self, allocation, placement='best_fit'):
        if isinstance(placement, str):
            if placement not in _PLACEMENTS:
                raise ValueError(f'unknown placement {placement!r}; available: {available_placements()}')
            placement = _PLACEMENTS[placement]
        self.strategy = placement
        # ``allocation`` is anything with ``.nodes`` (e.g. runtime.allocation.
        # AllocationResources) or a plain list of NodeCapacity.
        self.nodes = {n.name: n.capacity for n in getattr(allocation, 'nodes', allocation)}
        if not self.nodes or len(self.nodes) != len(set(self.nodes)):
            raise ValueError('node capacities must be non-empty and unique')
        self.reserved = {name: Resources(0, 0, 0) for name in self.nodes}
        self.running: dict[str, Placement] = {}
        self.running_tasks: dict[str, Any] = {}

    def _free(self, name):
        cap, used = self.nodes[name], self.reserved[name]
        return Resources(cap.cpus-used.cpus, cap.memory_mib-used.memory_mib,
                         cap.dcus-used.dcus)

    def free(self, name: str | None = None):
        if name is not None:
            return self._free(name)
        return {n: self._free(n) for n in sorted(self.nodes)}

    def _fits(self, name, request):
        return request.resources.fits(self._free(name))

    @staticmethod
    def _split_total(total: Resources, combo: tuple[str, ...], hint: Resources):
        """Return deterministic, capacity-independent minimum shares.

        This helper is retained for callers that only have a topology hint.
        The placement search uses ``_allocate_total`` below so it can account
        for each node's actual free vector.
        """
        n = len(combo)
        if any(asdict(hint).values()) and total == Resources(hint.cpus * n,
                                                             hint.memory_mib * n,
                                                             hint.dcus * n):
            return {name: hint for name in combo}
        values = []
        for value in asdict(total).values():
            base, remainder = divmod(value, n)
            values.append([base + (i < remainder) for i in range(n)])
        return {name: Resources(values[0][i], values[1][i], values[2][i])
                for i, name in enumerate(combo)}

    @staticmethod
    def _allocate_total(total: Resources, combo: tuple[str, ...], free: dict[str, Resources],
                        minimum: Resources, cpus_per_rank: int = 1,
                        memory_floor_fraction: float = 0.5):
        """Find an exact non-uniform split bounded by each node's free vector.

        CPU shares are whole ranks (multiples of ``cpus_per_rank``) and every
        node of the combination receives at least one rank, so each Slurm
        component launches real ranks.  Memory is never split independently
        of CPUs: a node receives at least ``memory_floor_fraction`` of its
        CPU-proportional share (a zero ``--mem`` means *all node memory* to
        Slurm); the remainder follows free memory.  DCUs follow free DCUs.
        """
        if any(minimum_value < 0 for minimum_value in asdict(minimum).values()):
            raise ValueError('minimum per-node resources must be non-negative')
        if any(getattr(minimum, key) * len(combo) > getattr(total, key)
               for key in ('cpus', 'memory_mib', 'dcus')):
            return None
        cpr = max(1, int(cpus_per_rank))
        if total.cpus % cpr:
            return None
        shares = {name: dict(cpus=minimum.cpus, memory_mib=minimum.memory_mib, dcus=minimum.dcus)
                  for name in combo}
        # CPUs: whole ranks, greedily in combination order.
        remaining = total.cpus - minimum.cpus * len(combo)
        for name in combo:
            room = free[name].cpus - shares[name]['cpus']
            if room < 0:
                return None
            take = min(remaining, room - room % cpr)
            shares[name]['cpus'] += take
            remaining -= take
        if remaining:
            return None
        if total.cpus and any(shares[n]['cpus'] < cpr or shares[n]['cpus'] % cpr for n in combo):
            return None
        # Memory: CPU-proportional floor, then greedy remainder.
        if total.memory_mib:
            for name in combo:
                share = shares[name]['cpus'] / total.cpus if total.cpus else 1 / len(combo)
                floor = -(-int(total.memory_mib * share * memory_floor_fraction) // 1)
                shares[name]['memory_mib'] = max(shares[name]['memory_mib'], floor)
            remaining = total.memory_mib - sum(shares[n]['memory_mib'] for n in combo)
            if remaining < 0:
                return None
            for name in combo:
                room = free[name].memory_mib - shares[name]['memory_mib']
                if room < 0:
                    return None
                take = min(remaining, room)
                shares[name]['memory_mib'] += take
                remaining -= take
            if remaining:
                return None
        # DCUs: greedy within free DCUs.
        remaining = total.dcus - minimum.dcus * len(combo)
        for name in combo:
            room = free[name].dcus - shares[name]['dcus']
            if room < 0:
                return None
            take = min(remaining, room)
            shares[name]['dcus'] += take
            remaining -= take
        if remaining:
            return None
        return {name: Resources(**values) for name, values in shares.items()}

    def place(self, task_id: str, request: PlacementRequest,
              node_order: list[str] | None = None, task=None) -> Placement | None:
        if task_id in self.running:
            raise ValueError(f'task already reserved: {task_id}')
        order = [n for n in (node_order or sorted(self.nodes)) if n in self.nodes]
        if len(order) != len(self.nodes):
            raise ValueError('node_order must contain every allocation node exactly once')
        if request.total_resources is None:
            candidates = [n for n in order if self._fits(n, request)]
        else:
            # A total request may fit only after it is split across nodes.  A
            # node is a candidate when it has any free dimension; exact share
            # feasibility is checked for every combination below.
            candidates = [n for n in order if any(asdict(self._free(n)).values())]
        if request.nodes and len(candidates) < request.nodes:
            return None
        # Best-fit minimizes the residual resource vector, with node order as
        # the only deterministic tie-break.  For a gang all members receive
        # the same per-node request and are committed together.
        valid = []
        sizes = [request.nodes] if request.nodes else range(1, len(candidates) + 1)
        for size in sizes:
            for combo in combinations(candidates, size):
                if request.total_resources is None:
                    allocation = {n: request.resources for n in combo}
                else:
                    allocation = self._allocate_total(
                        request.total_resources, combo,
                        {n: self._free(n) for n in combo}, request.resources,
                        request.cpus_per_rank)
                if allocation is not None and all(allocation[n].fits(self._free(n)) for n in combo):
                    valid.append((combo, allocation))
        if not valid:
            return None

        ctx = PlacementContext(task_id, task, request, self.free(), dict(self.nodes),
                               dict(self.running), order, dict(self.running_tasks))
        selected, allocation = self.strategy(valid, ctx)
        placement = Placement(task_id, tuple(selected), request, allocation)
        for name in selected:
            old = self.reserved[name]
            need = allocation[name]
            self.reserved[name] = Resources(old.cpus + need.cpus,
                                            old.memory_mib + need.memory_mib,
                                            old.dcus + need.dcus)
        self.running[task_id] = placement
        if task is not None:
            self.running_tasks[task_id] = task
        self._assert_invariants()
        return placement

    def release(self, task_id: str):
        placement = self.running.pop(task_id)
        self.running_tasks.pop(task_id, None)
        for name in placement.nodes:
            old = self.reserved[name]
            need = placement.resources_by_node[name]
            self.reserved[name] = Resources(old.cpus - need.cpus,
                                            old.memory_mib - need.memory_mib,
                                            old.dcus - need.dcus)
        self._assert_invariants()
        return placement

    def reserve_fixed(self, task_id: str, resources_by_node: dict[str, Resources],
                      request: PlacementRequest | None = None):
        """Atomically reserve a known node set.

        This is used when an external/runtime Task has already been placed by
        a higher-level policy.  It still performs the same fit and invariant
        checks as the search-based placer.
        """
        if task_id in self.running or not resources_by_node:
            raise ValueError('invalid or duplicate fixed reservation')
        if any(name not in self.nodes for name in resources_by_node):
            raise ValueError('fixed reservation references an unknown node')
        if any(not need.fits(self._free(name))
               for name, need in resources_by_node.items()):
            raise ValueError('fixed reservation does not fit')
        if request is None:
            first = next(iter(resources_by_node.values()))
            request = PlacementRequest(len(resources_by_node), first)
        placement = Placement(task_id, tuple(resources_by_node), request,
                              dict(resources_by_node))
        for name, need in resources_by_node.items():
            old = self.reserved[name]
            self.reserved[name] = Resources(old.cpus + need.cpus,
                                            old.memory_mib + need.memory_mib,
                                            old.dcus + need.dcus)
        self.running[task_id] = placement
        self._assert_invariants()
        return placement

    def _assert_invariants(self):
        for name, cap in self.nodes.items():
            used, free = self.reserved[name], self._free(name)
            if min(used.cpus, used.memory_mib, used.dcus) < 0:
                raise AssertionError(f'negative reservation on {name}')
            if not Resources(used.cpus, used.memory_mib, used.dcus).fits(cap):
                raise AssertionError(f'resource overcommit on {name}')
            if used.cpus + free.cpus != cap.cpus or used.memory_mib + free.memory_mib != cap.memory_mib or used.dcus + free.dcus != cap.dcus:
                raise AssertionError(f'ledger invariant violated on {name}')

    def snapshot(self):
        return {'capacity': {n: asdict(c) for n, c in sorted(self.nodes.items())},
                'reserved': {n: asdict(c) for n, c in sorted(self.reserved.items())},
                'free': {n: asdict(c) for n, c in sorted(self.free().items())},
                'running_tasks': {k: v.as_dict() for k, v in sorted(self.running.items())}}

RELAYOUT_MODES = {'unspecified', 'fixed', 'free'}


def task_request(task, fallback) -> PlacementRequest:
    """Convert a TaskSpec's explicit placement fields (or the ``fallback``
    request callback for Tasks without explicit topology) into a request.

    Reads TaskSpec fields only; ``task.contract`` stays opaque here.
    """
    if task.placement_policy == 'reject':
        raise ValueError('Task rejected automatic admission: ' +
                         (task.placement_reason or 'incompatible execution topology'))
    if task.relayout not in RELAYOUT_MODES:
        raise ValueError(f'unknown relayout mode {task.relayout!r}')
    has_total = bool(task.total_cpus or task.total_memory_mib or task.total_dcus)
    if has_total and not task.distributed:
        raise ValueError('total resource requests require distributed=True')
    if (task.distributed or has_total or task.nodes != 1 or task.memory_per_node_mib or
            task.dcus_per_node or task.cpus_per_rank != 1 or task.ranks_per_node != 1 or
            task.launcher != 'shell'):
        per_node = Resources(task.ranks_per_node * task.cpus_per_rank,
                             task.memory_per_node_mib, task.dcus_per_node)
        total = None
        if task.distributed and task.relayout != 'fixed':
            total = Resources(task.total_cpus or per_node.cpus * task.nodes,
                              task.total_memory_mib or per_node.memory_mib * task.nodes,
                              task.total_dcus or per_node.dcus * task.nodes)
        minimum = Resources(0, 0, 0) if task.relayout == 'free' else per_node
        # ``free`` relayout frees the node count as well as the per-node layout:
        # a single-node launcher (``srun -n 8``) may then span nodes.  Before
        # P7 the node count stayed pinned, so P6 relayout could never split.
        nodes = 0 if (task.auto_nodes or task.relayout == 'free') else task.nodes
        runtime_launcher = ('mpi' if task.launcher in {'srun', 'mpirun', 'mpiexec', 'mpiexec.hydra'}
                            and (task.distributed or task.total_ranks > 1) else 'shell')
        return PlacementRequest(nodes, minimum, task.ranks_per_node,
                                task.cpus_per_rank, runtime_launcher, total,
                                bool(total))
    value = fallback(task)
    if isinstance(value, PlacementRequest):
        return value
    if not isinstance(value, Resources):
        raise TypeError('request callback must return Resources or PlacementRequest')
    # Opaque payload: reserve the whole request as one conservative
    # single-node step whose CPUs all belong to one task (``srun -c N``), so
    # the reservation and the Step agree.  Never remapped across nodes.
    if task.placement_policy == 'original_only':
        return PlacementRequest(1, value, ranks_per_node=1,
                                cpus_per_rank=max(1, value.cpus),
                                launcher='shell')
    return PlacementRequest(1, value)
