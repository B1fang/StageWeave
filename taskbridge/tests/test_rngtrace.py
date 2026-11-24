import random
import tempfile
import types
import unittest
from pathlib import Path

from taskbridge.adapters.dpgen.rngtrace import trace_submissions


class RNGTraceTests(unittest.TestCase):
    def test_trace_is_observational_and_restores_hook(self):
        class Submission:
            def generate_jobs(self):
                random.shuffle([0, 1])

        module = types.SimpleNamespace()
        original = lambda: Submission()
        module.make_submission = original
        with tempfile.TemporaryDirectory() as tmp:
            random.seed(1234)
            before = random.getstate()
            with trace_submissions(module, Path(tmp) / 'trace.jsonl'):
                sub = module.make_submission()
                after_construct = random.getstate()
                sub.generate_jobs()
            self.assertEqual(before, after_construct)
            self.assertIs(module.make_submission, original)
            labels = [line for line in (Path(tmp) / 'trace.jsonl').read_text().splitlines()]
            self.assertEqual(len(labels), 4)
            self.assertIn('before_generate_jobs', labels[2])


if __name__ == '__main__':
    unittest.main()
