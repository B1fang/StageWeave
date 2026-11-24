"""Layer 1 — execution: Slurm Job Steps, allocation discovery, file staging,
launcher-topology parsing and payload scripts.

Depends only on ``model``.  Never decides *what* to run; it runs what the
scheduling layer reserved.
"""
from .allocation import AllocationResources
from .local import LocalRuntime
from .multinode import MultiNodeSlurmRuntime
from .slurm import SlurmRuntime
from .staging import DispatcherStaging, NoStaging, contract_copy

__all__ = ['AllocationResources', 'DispatcherStaging', 'LocalRuntime', 'MultiNodeSlurmRuntime',
           'NoStaging', 'SlurmRuntime', 'contract_copy']
