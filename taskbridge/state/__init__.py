"""Layer 1 — durable workflow state (Tasks, Scopes, events, future scopes).

Depends only on ``model``.  Knows nothing about resources or execution.
"""
from .graph import DynamicGraph
from .manager import DependencyManager

__all__ = ['DependencyManager', 'DynamicGraph']
