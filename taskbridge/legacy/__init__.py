"""Compatibility layer for code written against the pre-layering flat API.

* :mod:`taskbridge.legacy.schedulers` – historical scheduler class names.
* :mod:`taskbridge.legacy.runtimes`, :mod:`~taskbridge.legacy.predictors`,
  :mod:`~taskbridge.legacy.launch` – historical defaults (DPDispatcher
  staging, DP-GEN ETA inference, DP-GEN-aware command analysis).
* Old module paths (``taskbridge.slurm``, ``taskbridge.multinode``, ...)
  are served by an import hook as synthetic modules re-exporting the new
  locations, so archived experiment scripts (whose hashes are recorded in
  SOURCE_MANIFEST files) run unmodified.  New code must not use them.
"""
import importlib
import importlib.abc
import importlib.util
import sys
import types

# old flat module -> new modules whose names it re-exports
LEGACY_MODULES = {  # later modules override earlier names
    'core': ['model.task', 'state.manager', 'runtime.local'],
    'resources': ['model.resources'],
    'dynamic': ['state.graph', 'scheduling.events'],
    'slurm': ['model.resources', 'runtime.staging', 'adapters.dpdispatcher.staging', 'runtime.slurm',
              'legacy.schedulers', 'legacy.runtimes'],
    'multinode': ['model.placement', 'runtime.allocation', 'scheduling.placement', 'runtime.staging',
                  'adapters.dpdispatcher.staging', 'runtime.multinode', 'legacy.schedulers', 'legacy.runtimes'],
    'strategy': ['scheduling.eta', 'legacy.predictors'],
    'rulebased': ['scheduling.eta', 'scheduling.policy', 'adapters.dpgen.scheduling', 'legacy.schedulers',
                  'legacy.predictors'],
    'engine': ['scheduling.engine'],
    'policy': ['scheduling.policy'],
    'ledger': ['scheduling.ledger'],
    'staging': ['runtime.staging', 'adapters.dpdispatcher.staging'],
    'execution': ['runtime.launch', 'adapters.dpdispatcher.resources', 'legacy.launch'],
    'payload': ['runtime.payload'],
    'dpgen': ['adapters.dpgen.capture'],
    'dpgen_policy': ['adapters.dpgen.scheduling'],
    'dpgen_rng': ['adapters.dpgen.rng'],
    'rngtrace': ['adapters.dpgen.rngtrace'],
    'scientific_rng': ['adapters.scientific_rng'],
}


class _LegacyFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    prefix = 'taskbridge.'

    def find_spec(self, fullname, path, target=None):
        if fullname.startswith(self.prefix) and fullname[len(self.prefix):] in LEGACY_MODULES:
            return importlib.util.spec_from_loader(fullname, self)
        return None

    def create_module(self, spec):
        return types.ModuleType(spec.name)

    def exec_module(self, module):
        old = module.__name__[len(self.prefix):]
        sources = LEGACY_MODULES[old]
        module.__doc__ = f'Legacy alias of {", ".join("taskbridge." + s for s in sources)}.'
        for source in sources:
            real = importlib.import_module(self.prefix + source)
            for name, value in vars(real).items():
                if not name.startswith('__'):
                    setattr(module, name, value)


def install():
    if not any(isinstance(f, _LegacyFinder) for f in sys.meta_path):
        sys.meta_path.append(_LegacyFinder())
