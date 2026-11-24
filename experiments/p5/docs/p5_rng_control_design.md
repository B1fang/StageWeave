# P5-F Adapter-owned scientific RNG

StageWeave now has a small RNG boundary for DP-GEN adapters.  `ScientificRNGProvider`
derives independent Python `random.Random` streams from `(master_seed, logical_ids)`.
The scheduler, DAG manager and Slurm runtime do not see or consume these streams.

`bind_dpgen_scientific_rng()` temporarily replaces only the `random` reference in
the selected DP-GEN modules (`dpgen.generator.run` and
`dpgen.generator.lib.lammps` by default).  DPDispatcher's module and the process
global `random` module remain unchanged.  A lock serializes the short scientific
control call while tasks themselves remain asynchronously executable.

The intended Adapter boundaries are `(iteration, "train")`,
`(iteration, "md")`, and `(iteration, "select", system_id)`.  The binding is a
primitive; it is not yet inserted into the existing full DP-GEN driver because
the current P5 workflow still has separate native and controlled-baseline
processes.  Callers must wrap the actual `make_train`, model-deviation generation,
or per-system selection function at the point where it is invoked.

DP-GEN's `np.random.default_rng()` path for `shuffle_poscar` is intentionally
separate. `get_numpy_rng()` and the opt-in `bind_dpgen_numpy_rng()` are
provided. The latter patches only the audited DP-GEN modules' `np` facade; it
does not mutate process-global `np.random`. The current DeePMD + LAMMPS + ABACUS
P5 path must still pass this binding explicitly when `shuffle_poscar` is enabled;
Python RNG binding alone does not claim NumPy RNG isolation.

The binding primitives are unit-tested with fake DP-GEN module objects. They
are not yet wired into the historical P5-E driver, because that driver uses
separate native and controlled-baseline worker processes. The next integration
change should wrap the actual `make_train`, model-deviation generation, and
per-system Select calls with the corresponding logical stream, then compare a
controlled baseline against StageWeave.

## Control-plane environment

The repository already contains the offline NumPy/DP-GEN environment under
`provisioning/site`; no system installation or root access is needed. The
reproducible local validation command is:

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover \
  -s taskbridge/tests -p 'test_*.py'
```

This currently passes **55 tests**, including the NumPy binding test.
