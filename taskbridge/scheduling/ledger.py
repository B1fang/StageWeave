"""Resource ledgers: the pluggable resource model of the scheduling engine.

A ledger answers three questions for the engine and for policies:

* ``request_total(task)`` – the aggregate resource vector a Task needs (used
  by policies for ordering/packing without knowing the placement model);
* ``reserve(task)`` – atomically reserve the Task, returning a
  :class:`Reservation` whose ``runtime_arg`` is what the paired Runtime's
  ``launch(task, attempt, runtime_arg)`` expects, or ``None`` when it does not
  fit right now;
* ``release(task_id)``.

Two implementations exist: :class:`PoolLedger` (one global vector, used with
``SlurmRuntime``) and :class:`NodeLedger` (per-node gang placement, used with
``MultiNodeSlurmRuntime``).  Every policy works with either.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from ..model.resources import Resources
from .placement import NodeResourceManager, task_request


@dataclass(frozen=True)
class Reservation:
    task_id: str
    runtime_arg: Any
    total: Resources


def _add(a, b):
    return Resources(a.cpus + b.cpus, a.memory_mib + b.memory_mib, a.dcus + b.dcus)


def _sub(a, b):
    return Resources(a.cpus - b.cpus, a.memory_mib - b.memory_mib, a.dcus - b.dcus)


class PoolLedger:
    """A single resource vector for a single-node allocation."""

    def __init__(self, capacity: Resources, request):
        self.capacity = capacity
        self._request = request
        self.reserved: dict[str, Resources] = {}

    def request(self, task) -> Resources:
        need = self._request(task)
        if not isinstance(need, Resources):
            raise TypeError('PoolLedger request callback must return Resources')
        return need

    def request_total(self, task) -> Resources:
        return self.request(task)

    def free(self) -> Resources:
        used = Resources(0, 0, 0)
        for value in self.reserved.values():
            used = _add(used, value)
        return _sub(self.capacity, used)

    free_total = free

    def reserve(self, task):
        if task.id in self.reserved:
            raise ValueError('task already reserved: ' + task.id)
        need = self.request(task)
        if not need.fits(self.capacity):
            raise ValueError('task cannot fit allocation: ' + task.id)
        if not need.fits(self.free()):
            return None
        self.reserved[task.id] = need
        return Reservation(task.id, need, need)

    def release(self, task_id):
        return self.reserved.pop(task_id)

    def snapshot(self):
        free = self.free()
        return {'capacity': asdict(self.capacity), 'free': asdict(free),
                'reserved': asdict(_sub(self.capacity, free))}

    def start_fields(self, before, after, reservation, selected, running):
        # Field set kept identical to the P4 lifecycle contract.
        return {'resources': asdict(reservation.total),
                'task_resources': asdict(reservation.total),
                'free': after['free'], 'free_before': before['free'],
                'free_after': after['free'],
                'reserved_before': before['reserved'],
                'reserved_after': after['reserved'],
                'free_semantics': 'after_start',
                'running_tasks': running, 'selected_tasks': selected,
                'capacity': before['capacity']}


class NodeLedger:
    """Per-node ledger with atomic gang placement (wraps NodeResourceManager)."""

    def __init__(self, manager, request, placement='best_fit'):
        self.nodes = (manager if isinstance(manager, NodeResourceManager)
                      else NodeResourceManager(manager, placement))
        self._fallback = request
        total = Resources(0, 0, 0)
        for cap in self.nodes.nodes.values():
            total = _add(total, cap)
        self.capacity = total

    def request(self, task):
        request = task_request(task, self._fallback)
        if request.nodes > len(self.nodes.nodes):
            raise ValueError(f'task requires {request.nodes} nodes but allocation has {len(self.nodes.nodes)}')
        return request

    def request_total(self, task) -> Resources:
        request = self.request(task)
        if request.total_resources is not None:
            return request.total_resources
        n = max(1, request.nodes)
        r = request.resources
        return Resources(r.cpus * n, r.memory_mib * n, r.dcus * n)

    def free(self):
        return self.nodes.free()

    def free_total(self) -> Resources:
        total = Resources(0, 0, 0)
        for value in self.nodes.free().values():
            total = _add(total, value)
        return total

    def reserve(self, task):
        request = self.request(task)
        placement = self.nodes.place(task.id, request, task=task)
        if placement is None:
            return None
        return Reservation(task.id, placement, self.request_total(task))

    def release(self, task_id):
        return self.nodes.release(task_id)

    def snapshot(self):
        return self.nodes.snapshot()

    def start_fields(self, before, after, reservation, selected, running):
        # Field set kept identical to the P5 lifecycle contract.
        placement = reservation.runtime_arg
        request = placement.request
        return {'task_resources': asdict(request.total_resources or request.resources),
                'placement': placement.as_dict(), 'selected_tasks': selected,
                'resource_snapshot_before': before, 'resource_snapshot_after': after,
                'running_tasks': running}

    def finish_fields(self, released):
        return {'placement': released.as_dict(), 'resources': self.nodes.snapshot()}
