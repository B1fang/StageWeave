#!/usr/bin/env python3
"""Compare the native and StageWeave P5-E scientific artifacts."""
from __future__ import annotations

import hashlib
import json
import pickle
import sys
from pathlib import Path

import numpy as np


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    root = Path(sys.argv[1]).resolve()
    native, stage = root / 'native_reference', root / 'stageweave'
    exact_paths = [
        'record.dpgen',
        'iter.000000/02.fp/candidate.shuffled.000.out',
        'iter.000000/02.fp/candidate.shuffled.001.out',
        'iter.000000/02.fp/task.000.000000/STRU',
        'iter.000000/02.fp/task.001.000000/STRU',
    ]
    exact = {p: (native / p).is_file() and (stage / p).is_file()
             and sha(native / p) == sha(stage / p) for p in exact_paths}
    rng = {}
    for name in ('rng.after_md.pkl', 'rng.after_fp.pkl', 'rng.final.pkl'):
        a = pickle.load((native / name).open('rb'))
        b = pickle.load((stage / name).open('rb'))
        rng[name] = {
            'python_mt_vector_equal': a[0][1][:-1] == b[0][1][:-1],
            'python_index_native': a[0][1][-1],
            'python_index_stageweave': b[0][1][-1],
            'numpy_state_equal': bool(np.array_equal(a[1][1], b[1][1])),
        }
    labels = {}
    for system in ('000', '001'):
        for field in ('energy.raw', 'force.raw', 'virial.raw'):
            p = f'iter.000000/02.fp/data.{system}/{field}'
            x = np.loadtxt(native / p)
            y = np.loadtxt(stage / p)
            labels[p] = {'shape_equal': x.shape == y.shape,
                         'max_abs_error': float(np.max(np.abs(x - y))),
                         'allclose_1e-8': bool(np.allclose(x, y, rtol=1e-8, atol=1e-8))}
    output = {'exact_artifacts': exact, 'rng': rng, 'labels': labels,
              'candidate_and_inputs_equal': all(exact.values()),
              'numpy_rng_equal': all(v['numpy_state_equal'] for v in rng.values()),
              'python_rng_exact': all(v['python_index_native'] == v['python_index_stageweave']
                                      and v['python_mt_vector_equal'] for v in rng.values()),
              'labels_within_tolerance': all(v['allclose_1e-8'] for v in labels.values())}
    print(json.dumps(output, indent=2, sort_keys=True))
    out = root / 'scientific_equivalence.json'
    out.write_text(json.dumps(output, indent=2, sort_keys=True) + '\n')
    return 0 if output['candidate_and_inputs_equal'] and output['numpy_rng_equal'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
