"""Deterministic audit hooks for DP-GEN/DPDispatcher control boundaries.

This module only observes the process-global RNG state.  It does not seed,
advance, restore, or otherwise alter either RNG.  It is intended for comparing
the native submission path with the Adapter capture path in a disposable
control-plane process.
"""

from contextlib import contextmanager
import hashlib
import json
import random
from pathlib import Path


def _snapshot(label):
    state = random.getstate()
    vector = state[1][:-1]
    return {
        'label': label,
        'index': state[1][-1],
        'vector_sha256': hashlib.sha256(repr(vector).encode()).hexdigest(),
    }


@contextmanager
def trace_submissions(run_module, output):
    """Trace make_submission and generate_jobs without changing behavior."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    original_make = run_module.make_submission

    def record(label):
        with output.open('a') as stream:
            stream.write(json.dumps(_snapshot(label), sort_keys=True) + '\n')

    def factory(*args, **kwargs):
        record('before_make_submission')
        submission = original_make(*args, **kwargs)
        record('after_make_submission')
        generate = getattr(submission, 'generate_jobs', None)
        if generate is not None:
            def traced_generate(*gargs, **gkwargs):
                record('before_generate_jobs')
                result = generate(*gargs, **gkwargs)
                record('after_generate_jobs')
                return result
            submission.generate_jobs = traced_generate
        return submission

    run_module.make_submission = factory
    try:
        yield record
    finally:
        run_module.make_submission = original_make
