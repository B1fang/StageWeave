"""StageWeave core: a pluggable, application-agnostic scheduler for multi-Task
scientific workflows inside a fixed Slurm allocation.

Layers (an arrow means "may import"):

    model  <-  state
    model  <-  runtime
    model  <-  scheduling
    model, runtime, scheduling  <-  adapters
    everything  <-  legacy

See docs/ARCHITECTURE.md.
"""
from .legacy import install as _install_legacy_aliases

_install_legacy_aliases()
