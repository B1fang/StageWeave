"""DP-GEN-specific binding of adapter-owned scientific RNG streams.

Only DP-GEN modules' ``random`` names are replaced.  The process-global
``random`` module and DPDispatcher remain untouched, so job grouping cannot
consume a scientific stream.  The binding is intentionally serialized: a
single Python process must not patch the same module while another scientific
control call is running.
"""
from __future__ import annotations

from contextlib import contextmanager
import importlib
import random
from threading import RLock
from typing import Iterable
from unittest.mock import patch

from ..scientific_rng import ScientificRNGProvider


DEFAULT_DPGEN_MODULES = (
    "dpgen.generator.run",
    "dpgen.generator.lib.lammps",
)
_BINDING_LOCK = RLock()


def _resolve_modules(modules: Iterable[object | str]):
    for module in modules:
        yield importlib.import_module(module) if isinstance(module, str) else module


@contextmanager
def bind_scientific_rng(rng: random.Random, modules=None):
    """Temporarily bind ``rng`` to module-level DP-GEN Python RNG references."""
    if not all(hasattr(rng, name) for name in ("randrange", "shuffle")):
        raise TypeError("scientific RNG must implement randrange() and shuffle()")
    selected = tuple(_resolve_modules(modules or DEFAULT_DPGEN_MODULES))
    targets = [module for module in selected if hasattr(module, "random")]
    with _BINDING_LOCK:
        with _patched_random_targets(targets, rng):
            yield


@contextmanager
def _patched_random_targets(targets, rng):
    patches = [patch.object(module, "random", rng) for module in targets]
    with _enter_patches(patches):
        yield


@contextmanager
def _enter_patches(patches):
    entered = []
    try:
        for item in patches:
            entered.append(item.__enter__())
        yield
    finally:
        for item in reversed(patches):
            item.__exit__(None, None, None)


@contextmanager
def bind_dpgen_scientific_rng(provider: ScientificRNGProvider, iteration: int,
                              stage: str, system_id: int | str | None = None,
                              modules=None, numpy_rng=None):
    """Bind the stream identified by an Adapter scientific decision."""
    logical_ids = (iteration, stage) if system_id is None else (
        iteration, stage, system_id)
    with bind_scientific_rng(provider.get_rng(*logical_ids), modules):
        if numpy_rng is None:
            yield
        else:
            with bind_dpgen_numpy_rng(numpy_rng, modules):
                yield


class _NumpyRandomProxy:
    def __init__(self, original, generator):
        self._original = original
        self._generator = generator

    def default_rng(self, *args, **kwargs):
        # DP-GEN's supported shuffle_poscar path calls default_rng() without
        # arguments.  Keep the supplied logical stream in that path.
        return self._generator

    def __getattr__(self, name):
        return getattr(self._generator, name)


class _NumpyProxy:
    def __init__(self, original, generator):
        self._original = original
        self.random = _NumpyRandomProxy(original.random, generator)

    def __getattr__(self, name):
        return getattr(self._original, name)


@contextmanager
def bind_dpgen_numpy_rng(rng, modules=None):
    """Bind a NumPy Generator without mutating process-global ``np.random``.

    This covers DP-GEN's module-level ``np`` references, including the
    ``default_rng()`` call used by ``shuffle_poscar``.  It is opt-in because
    replacing a module's NumPy facade is only safe for the audited functions.
    """
    selected = tuple(_resolve_modules(modules or DEFAULT_DPGEN_MODULES))
    targets = [module for module in selected if hasattr(module, "np")]
    proxies = [(module, _NumpyProxy(module.np, rng)) for module in targets]
    with _BINDING_LOCK:
        patches = [patch.object(module, "np", proxy) for module, proxy in proxies]
        with _enter_patches(patches):
            yield
