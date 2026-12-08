"""The scheduler may reorder Ready Tasks freely only because the application
adapter makes scientific decisions independent of completion order.

For DP-GEN that decision is Select (``make_fp``): its candidates and FP inputs
must not depend on (a) the order in which Systems are selected or (b) the
process-global ``random``/``numpy`` state the adapter carries between calls.
Uses real DP-GEN 0.14.0 on the preserved P2 fixture (no numerics are run).
"""
import hashlib
import json
import os
import random
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'experiments/p2/results/run_1146607/results/005/ready_system/system_views'
PSEUDO = ROOT / 'provisioning/abacus-develop-3.9.0/source/module_elecstate/test/support'
ARCHIVE = ROOT / 'experiments/p5/results/p5f_rng_real_path.json'


def _digest(path):
    h = hashlib.sha256()
    for child in sorted(path.rglob('*')):
        if child.is_file() and not child.is_symlink():
            h.update(str(child.relative_to(path)).encode()); h.update(child.read_bytes())
    return h.hexdigest()


@unittest.skipUnless(FIXTURE.is_dir() and PSEUDO.is_dir(), 'P2 fixture or ABACUS pseudo not available')
class SelectOrderInvarianceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import dpgen.generator.run as dpgen_run
        from taskbridge.adapters.dpgen.rng import bind_dpgen_scientific_rng
        from taskbridge.adapters.scientific_rng import ScientificRNGProvider
        cls.dpgen_run = dpgen_run
        cls.bind_rng = staticmethod(bind_dpgen_scientific_rng)
        cls.provider = ScientificRNGProvider(20261119)

    def select(self, system_id):
        with tempfile.TemporaryDirectory() as td:
            view = Path(td) / 'view'
            shutil.copytree(FIXTURE / f'{system_id:03d}', view, symlinks=True)
            shutil.rmtree(view / 'iter.000000/02.fp', ignore_errors=True)
            config = json.loads((view / 'config.json').read_text())
            config['jdata']['fp_pp_path'] = str(PSEUDO)
            config['jdata']['fp_pp_files'] = ['Si.upf']
            mdata = self.dpgen_run.convert_mdata(config['mdata'])
            old = Path.cwd(); os.chdir(view)
            try:
                with self.bind_rng(self.provider, 0, 'select', system_id,
                               numpy_rng=self.provider.get_numpy_rng(0, 'select', system_id)):
                    self.dpgen_run.make_fp(0, config['jdata'], mdata)
            finally:
                os.chdir(old)
            fp = view / 'iter.000000/02.fp'
            candidates = sorted(line for p in fp.glob('candidate.shuffled.*.out')
                                for line in p.read_text().splitlines() if line.strip())
            tasks = sorted(p.name for p in fp.glob('task.*'))
            return {'candidate_count': len(candidates),
                    'candidate_sha256': hashlib.sha256('\n'.join(candidates).encode()).hexdigest(),
                    'task_count': len(tasks),
                    'task_hashes': {t: _digest(fp / t) for t in tasks}}

    def run_order(self, order, global_seed):
        results = {}
        for sid in order:
            # The adapter carries global RNG state between Selects in whatever
            # order Systems complete; perturb it to prove it is not consumed.
            random.seed(global_seed + sid); np.random.seed(global_seed + sid)
            results[str(sid)] = self.select(sid)
        return results

    def test_select_is_independent_of_order_and_global_rng_state(self):
        forward = self.run_order((0, 1), 1)
        reverse = self.run_order((1, 0), 9999)
        self.assertEqual(forward, reverse)
        self.assertGreater(forward['1']['candidate_count'], forward['0']['candidate_count'])

    def test_matches_archived_p5f_result(self):
        if not ARCHIVE.is_file():
            self.skipTest('archived P5-F result not available')
        archived = json.loads(ARCHIVE.read_text())['system_results']
        self.assertEqual(self.run_order((0, 1), 42), archived)


class SortedGlobTests(unittest.TestCase):
    """DP-GEN ``make_train`` globs ``iter.*/02.fp/data.*`` unsorted, so the
    next model's training-system order would follow directory (completion)
    order.  The adapter binds a sorted ``glob`` inside DP-GEN only."""

    def test_dpgen_glob_is_sorted_only_while_bound(self):
        import glob
        import dpgen.generator.run as dpgen_run
        from taskbridge.adapters.dpgen.determinism import bind_sorted_glob
        with tempfile.TemporaryDirectory() as td:
            names = [f'data.{i:03d}' for i in (2, 0, 1, 10)]
            for name in names:
                (Path(td) / name).mkdir()
            pattern = os.path.join(td, 'data.*')
            with bind_sorted_glob():
                self.assertIsNot(dpgen_run.glob, glob)
                self.assertEqual(dpgen_run.glob.glob(pattern), sorted(glob.glob(pattern)))
                self.assertEqual(list(dpgen_run.glob.iglob(pattern)), sorted(glob.glob(pattern)))
                self.assertIs(glob.glob, glob.glob)  # process-global module untouched
            self.assertIs(dpgen_run.glob, glob)


if __name__ == '__main__':
    unittest.main()
