#!/usr/bin/env python3
"""Compare every StageWeave case of a P6 run with the native Controlled Baseline.

Two classes of checks, per iteration:

* RNG-determined artifacts must be byte-identical: training seeds
  (``00.train/*/input.json``), LAMMPS inputs incl. velocity seeds
  (``01.model_devi/task.*/input.lammps``), selected candidates
  (``02.fp/candidate.shuffled.*.out``) and ``record.dpgen``.  These prove the
  scientific streams are independent of scheduling across iterations.
* Numerical artifacts (FP geometry and labels) depend on DCU training/MD
  floating point and are compared with tolerances; differences are reported,
  not hidden.

Usage: verify_p6.py RUN_DIR [ITERATIONS]
"""
from __future__ import annotations

import hashlib
import json
import pickle
import sys
from pathlib import Path

import numpy as np


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rel_files(root: Path, pattern: str):
    return sorted(str(p.relative_to(root)) for p in root.glob(pattern) if p.is_file())


def exact(native: Path, case: Path, patterns):
    out = {}
    for pattern in patterns:
        a, b = rel_files(native, pattern), rel_files(case, pattern)
        out[pattern] = {'native_files': len(a), 'same_file_set': a == b,
                        'mismatched': [p for p in a if p in b and sha(native / p) != sha(case / p)],
                        'passed': bool(a) and a == b and all(sha(native / p) == sha(case / p) for p in a)}
    return out


def numeric(native: Path, case: Path, it_dir: str):
    out = {}
    for field in ('energy.raw', 'force.raw', 'virial.raw', 'coord.raw', 'box.raw'):
        for p in rel_files(native, f'{it_dir}/02.fp/data.*/{field}'):
            if not (case / p).is_file():
                out[p] = {'present': False}; continue
            x, y = np.loadtxt(native / p, ndmin=1), np.loadtxt(case / p, ndmin=1)
            same = x.shape == y.shape
            out[p] = {'present': True, 'shape_equal': same,
                      'max_abs_error': float(np.max(np.abs(x - y))) if same else None,
                      'allclose_1e-6': bool(same and np.allclose(x, y, rtol=1e-6, atol=1e-6))}
    return out


def rng_states(native: Path, case: Path, it: int):
    out = {}
    for name in (f'rng.iter{it}.final.pkl',):
        a = pickle.load((native / name).open('rb')); b = pickle.load((case / name).open('rb'))
        out[name] = {'python_mt_vector_equal': a[0][1][:-1] == b[0][1][:-1],
                     'python_index_native': a[0][1][-1], 'python_index_stageweave': b[0][1][-1],
                     'numpy_state_equal': bool(np.array_equal(a[1][1], b[1][1]))}
    return out


def compare(native: Path, case: Path, iterations: int):
    result = {'iterations': {}}
    for it in range(iterations):
        d = f'iter.{it:06d}'
        rng_exact = exact(native, case, [f'{d}/00.train/*/input.json',
                                         f'{d}/01.model_devi/task.*/input.lammps',
                                         f'{d}/02.fp/candidate.shuffled.*.out'])
        result['iterations'][it] = {'rng_determined_exact': rng_exact,
                                    'fp_inputs_exact': exact(native, case, [f'{d}/02.fp/task.*/STRU']),
                                    'labels_and_geometry': numeric(native, case, d),
                                    'process_global_rng': rng_states(native, case, it)}
    result['record_dpgen_exact'] = sha(native / 'record.dpgen') == sha(case / 'record.dpgen')
    result['rng_equivalent'] = result['record_dpgen_exact'] and all(
        v['passed'] for it in result['iterations'].values() for v in it['rng_determined_exact'].values())
    labels = [v for it in result['iterations'].values() for v in it['labels_and_geometry'].values()]
    result['labels_within_1e-6'] = bool(labels) and all(v.get('allclose_1e-6') for v in labels)
    return result


def main():
    run = Path(sys.argv[1]).resolve(); iterations = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    native = run / 'native'
    cases = [p for p in sorted(run.iterdir()) if p.is_dir() and p.name != 'native' and (p / 'accepted.json').is_file()]
    report = {'baseline': 'native (Controlled Baseline: same scientific RNG streams)',
              'cases': {c.name: compare(native, c, iterations) for c in cases}}
    report['all_rng_equivalent'] = bool(cases) and all(c['rng_equivalent'] for c in report['cases'].values())
    (run / 'scientific_equivalence.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps({k: {'rng_equivalent': v['rng_equivalent'], 'labels_within_1e-6': v['labels_within_1e-6']}
                      for k, v in report['cases'].items()}, indent=2))
    return 0 if report['all_rng_equivalent'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
