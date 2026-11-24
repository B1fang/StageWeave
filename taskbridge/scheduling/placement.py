"""Per-node resource ledger with gang placement and non-uniform splitting.

Also translates a TaskSpec's explicit topology into a PlacementRequest.
"""
from __future__ import annotations

from dataclasses import asdict
from itertools import combinations

from ..model.placement import Placement, PlacementRequest
from ..model.resources import Resources


class NodeResourceManager:
    """Atomic per-node resource ledger with gang reservation semantics."""

    def __init__(self, allocation):
        # ``allocation`` is anything with ``.nodes`` (e.g. runtime.allocation.
        # AllocationResources) or a plain list of NodeCapacity.
        self.nodes = {n.name: n.capacity for n in getattr(allocation, 'nodes', allocation)}
        if not self.nodes or len(self.nodes) != len(set(self.nodes)):
            raise ValueError('node capacities must be non-empty and unique')
        self.reserved = {name: Resources(0, 0, 0) for name in self.nodes}
        self.running: dict[str, Placement] = {}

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
              node_order: list[str] | None = None) -> Placement | None:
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

        def score(item):
            combo, allocation = item
            residual = []
            for n in combo:
                free = self._free(n); used = allocation[n]
                residual.append(Resources(free.cpus-used.cpus,
                                          free.memory_mib-used.memory_mib,
                                          free.dcus-used.dcus))
            return (len(combo), sum(x.cpus for x in residual),
                    sum(x.memory_mib for x in residual),
                    sum(x.dcus for x in residual),
                    tuple(order.index(n) for n in combo))
        selected, allocation = min(valid, key=score)
        placement = Placement(task_id, tuple(selected), request, allocation)
        for name in selected:
            old = self.reserved[name]
            need = allocation[name]
            self.reserved[name] = Resources(old.cpus + need.cpus,
                                            old.memory_mib + need.memory_mib,
                                            old.dcus + need.dcus)
        self.running[task_id] = placement
        self._assert_invariants()
        return placement

    def release(self, task_id: str):
        placement = self.running.pop(task_id)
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

def task_request(task, fallback) -> PlacementRequest:
    """Convert explicit TaskSpec placement fields or a fallback callback."""
    execution = (task.contract or {}).get('execution', {})
    # Old non-DP-GEN callers have no execution contract.  Preserve their
    # historical fallback semantics; only captured Tasks with explicit adapter
    # provenance receive the conservative original-only treatment.
    policy = execution.get('placement_policy') if execution else None
    if policy is None and execution:
        policy = getattr(task, 'placement_policy', 'original_only')
    if policy == 'reject':
        raise ValueError('Task command/resource contract rejected automatic admission: ' +
                         str(execution.get('reason', 'incompatible execution topology')))
    relayout_controlled = 'rank_relayout_supported' in execution
    relayout_enabled = bool(execution.get('rank_relayout_enabled', False))
    has_total = bool(task.total_cpus or task.total_memory_mib or task.total_dcus)
    if has_total and not task.distributed:
        raise ValueError('total resource requests require distributed=True')
    if (task.distributed or task.total_cpus or task.total_memory_mib or task.total_dcus or
            task.nodes != 1 or task.memory_per_node_mib or task.dcus_per_node or
            task.cpus_per_rank != 1 or task.ranks_per_node != 1 or task.launcher != 'shell'):
        per_node = Resources(task.ranks_per_node * task.cpus_per_rank,
                             task.memory_per_node_mib, task.dcus_per_node)
        total = None
        if task.distributed and (not relayout_controlled or relayout_enabled):
            total = Resources(task.total_cpus or per_node.cpus * task.nodes,
                              task.total_memory_mib or per_node.memory_mib * task.nodes,
                              task.total_dcus or per_node.dcus * task.nodes)
        minimum = Resources(0, 0, 0) if (relayout_controlled and relayout_enabled) else per_node
        nodes = 0 if task.auto_nodes else task.nodes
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
    # For an opaque/original-only payload, reserve the complete stage budget as
    # one conservative single-node step.  This is not a claim about MPI ranks;
    # it prevents the old 8-CPU reservation -> ``srun -c1`` mismatch while
    # keeping the scheduler from remapping the command across nodes.
    if policy == 'original_only':
        return PlacementRequest(1, value, ranks_per_node=1,
                                cpus_per_rank=max(1, value.cpus),
                                launcher='shell')
    return PlacementRequest(1, value)
