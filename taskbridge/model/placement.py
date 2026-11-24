"""Placement data types shared by the scheduling ledger and the runtimes."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .resources import Resources


@dataclass(frozen=True)
class NodeCapacity:
    name: str
    capacity: Resources

@dataclass(frozen=True)
class PlacementRequest:
    """Per-node request for one Task.

    ``nodes`` is the gang size.  ``resources`` is required on every selected
    node.  A Task with ``nodes=2`` is one MPI Job Step, not two independent
    tasks.
    """

    nodes: int
    resources: Resources
    ranks_per_node: int = 1
    cpus_per_rank: int = 1
    launcher: str = 'shell'
    total_resources: Resources | None = None
    distributed: bool = False

    def __post_init__(self):
        if self.nodes < 0 or self.ranks_per_node < 1 or self.cpus_per_rank < 1:
            raise ValueError('nodes must be non-negative and ranks/cpus must be positive')
        if self.nodes == 0 and self.total_resources is None:
            raise ValueError('automatic node count requires total_resources')
        if self.total_resources is not None and not self.distributed:
            raise ValueError('total_resources requires distributed=True')

@dataclass(frozen=True)
class Placement:
    task_id: str
    nodes: tuple[str, ...]
    request: PlacementRequest
    resources_by_node: dict[str, Resources]

    def as_dict(self):
        return {'task_id': self.task_id, 'nodes': list(self.nodes),
                'request': {'nodes': self.request.nodes,
                            'resources': asdict(self.request.resources),
                            'total_resources': (asdict(self.request.total_resources)
                                                if self.request.total_resources else None),
                            'distributed': self.request.distributed,
                            'ranks_per_node': self.request.ranks_per_node,
                            'cpus_per_rank': self.request.cpus_per_rank,
                            'launcher': self.request.launcher},
                'resources_by_node': {n: asdict(r) for n, r in self.resources_by_node.items()}}
