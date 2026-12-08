"""Isolated native DP-GEN operations for P6 (one process per operation).

Usage: control.py MODE CONFIG STATE_IN [STATE_OUT]

The iteration is read from CONFIG (``iteration``), so one case directory can
run several DP-GEN iterations.  Every scientific generation boundary runs on
an adapter-owned RNG stream derived from (iteration, stage[, system_id]);
process-global ``random``/``numpy`` state is still carried between operations
in STATE_IN/STATE_OUT for audit only.  Every operation also runs with sorted
``glob`` inside DP-GEN (``bind_sorted_glob``) so directory order, which follows
Task completion order, cannot change the next model's training input.
"""
import hashlib, importlib, inspect, json, pickle, random, sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import dpgen.generator.run as d

from taskbridge.adapters.dpgen import capture_tasks, check_version
from taskbridge.adapters.dpgen.determinism import bind_sorted_glob
from taskbridge.adapters.dpgen.rng import bind_dpgen_scientific_rng
from taskbridge.adapters.scientific_rng import ScientificRNGProvider

mode = sys.argv[1]
config = json.loads(Path(sys.argv[2]).read_text())
j = config['jdata']; m = d.convert_mdata(config['mdata'])
iteration = int(config['iteration'])
master_seed = config.get('scientific_rng', {}).get('master_seed', 20261119)
provider = ScientificRNGProvider(master_seed)
check_version(d, importlib.import_module('dpdispatcher.submission'))
with open(sys.argv[3], 'rb') as f:
    r, n = pickle.load(f)
random.setstate(r); np.random.set_state(n)


def scientific_call(stage, function, *args, system_id=None):
    logical_ids = (iteration, stage) if system_id is None else (iteration, stage, system_id)
    with Path('scientific_rng.jsonl').open('a') as log:
        log.write(json.dumps({'master_seed': master_seed, 'logical_ids': logical_ids,
                              'derived_seed': provider.derive_seed(*logical_ids), 'mode': mode},
                             sort_keys=True) + '\n')
    with bind_dpgen_scientific_rng(provider, iteration, stage, system_id=system_id,
                                   numpy_rng=provider.get_numpy_rng(*logical_ids)):
        return function(*args)


def capture(stage, function):
    with capture_tasks(d, iteration, stage) as specs:
        scientific_call(stage, function, iteration, j, m)
    Path(f'capture_{stage}.json').write_text(json.dumps([asdict(t) for t in specs], indent=2))


def dispatch():
    if mode == 'make_train': scientific_call('train', d.make_train, iteration, j, m)
    elif mode == 'train': scientific_call('train', d.run_train, iteration, j, m)
    elif mode == 'capture_train': capture('train', d.run_train)
    elif mode == 'post_train': d.post_train(iteration, j, m)
    elif mode == 'make_md': scientific_call('md', d.make_model_devi, iteration, j, m)
    elif mode == 'md': scientific_call('md', d.run_model_devi, iteration, j, m)
    # Generate model-devi inputs exactly once while capturing; a separate planning
    # replay would consume a second stream and change LAMMPS velocity seeds.
    elif mode == 'capture_md': capture('md', d.run_model_devi)
    elif mode == 'make_fp': scientific_call('select', d.make_fp, iteration, j, m)
    elif mode == 'select':
        # Run inside a per-System view whose directory name is the System index.
        scientific_call('select', d.make_fp, iteration, j, m, system_id=int(Path.cwd().name))
    elif mode == 'fp': d.run_fp(iteration, j, m)
    elif mode == 'capture_fp':
        with capture_tasks(d, iteration, 'fp') as specs:
            d.run_fp(iteration, j, m)
        Path('capture_fp.json').write_text(json.dumps([asdict(t) for t in specs], indent=2))
    elif mode == 'post_fp':
        d.post_model_devi(iteration, j, m); d.post_fp(iteration, j)
        for stage in range(4, 9): d.record_iter('record.dpgen', iteration, stage)
    else:
        raise SystemExit('unknown mode: ' + mode)


with bind_sorted_glob():
    dispatch()
if len(sys.argv) > 4:
    with open(sys.argv[4], 'wb') as f:
        pickle.dump((random.getstate(), np.random.get_state()), f)
Path('runtime_versions.json').write_text(json.dumps(
    {'dpgen_source_sha256': hashlib.sha256(Path(inspect.getfile(d)).read_bytes()).hexdigest(),
     'python': sys.version}, indent=2))
