"""Layer 0 — pure data shared by every other layer.  Imports nothing else from taskbridge."""
from .placement import NodeCapacity, Placement, PlacementRequest
from .resources import Resources
from .task import TaskSpec, task_to_json

__all__ = ['NodeCapacity', 'Placement', 'PlacementRequest', 'Resources', 'TaskSpec', 'task_to_json']
