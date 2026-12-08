"""Directory-order determinism for DP-GEN control operations.

DP-GEN 0.14.0 ``make_train`` collects the previous iterations' labelled
systems with an *unsorted* ``glob.glob("iter.*/02.fp/data.*")``
(``dpgen/generator/run.py``), so the order of training systems in
``input.json`` follows the filesystem's directory order.  Under StageWeave the
FP tasks of different Systems finish, are merged and are post-processed in
completion order, so the directory order (and the next model's training
input) would depend on scheduling.

``bind_sorted_glob`` makes every ``glob.glob``/``glob.iglob`` call inside the
bound DP-GEN modules return lexicographically sorted results.  Like the RNG
binding it is applied to the Controlled Baseline as well, so both paths make
the same, order-independent decision.  The process-global ``glob`` module is
not modified.
"""
from __future__ import annotations

from contextlib import contextmanager
import glob as _glob
import importlib
from unittest.mock import patch

DEFAULT_MODULES = ('dpgen.generator.run',)


class _SortedGlob:
    def __init__(self, original):
        self._original = original

    def glob(self, *args, **kwargs):
        return sorted(self._original.glob(*args, **kwargs))

    def iglob(self, *args, **kwargs):
        return iter(self.glob(*args, **kwargs))

    def __getattr__(self, name):
        return getattr(self._original, name)


@contextmanager
def bind_sorted_glob(modules=DEFAULT_MODULES):
    targets = [importlib.import_module(m) if isinstance(m, str) else m for m in modules]
    targets = [m for m in targets if getattr(m, 'glob', None) is _glob]
    patches = [patch.object(m, 'glob', _SortedGlob(_glob)) for m in targets]
    for p in patches:
        p.start()
    try:
        yield
    finally:
        for p in reversed(patches):
            p.stop()
