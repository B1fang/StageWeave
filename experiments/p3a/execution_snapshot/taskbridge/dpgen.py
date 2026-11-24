"""Task capture at the native DP-GEN/DPDispatcher boundary. Use an isolated process."""
from contextlib import contextmanager
import hashlib
import importlib
import copy
import inspect
from pathlib import Path
from .core import TaskSpec

RUN_SHA = 'a4c322638e977816a461741921f1e28b249cf7ef3a0efdeb8d9aaa7158b78fe7'
DISPATCHER_SHA = '05e7a2e4974ed17810e276fee407e48ceb4f5490f9be12da68506588e208b947'


def check_version(run_module, submission_module):
    for module, expected in [(run_module, RUN_SHA), (submission_module, DISPATCHER_SHA)]:
        actual = hashlib.sha256(Path(inspect.getfile(module)).read_bytes()).hexdigest()
        if actual != expected: raise RuntimeError('unverified native source: '+actual)


@contextmanager
def capture_tasks(run_module, iteration, stage):
    """Keep native Task construction; replace execution only. Never calls generate_jobs.

    Must run in a dedicated adapter worker. No scientific state or RNG replay is
    implied by capturing tasks; E3 compatibility planning remains a separate step.
    """
    if stage not in {"md", "fp"}: raise ValueError("only MD/FP capture is supported")
    check_version(run_module, importlib.import_module("dpdispatcher.submission"))
    original = run_module.make_submission
    captured = []
    def factory(*args, **kwargs):
        native = original(*args, **kwargs)
        # Bind arguments rather than depending on which are passed positionally.
        bound = inspect.signature(original).bind(*args, **kwargs).arguments
        base = Path(bound['work_path']).resolve()
        specs = []
        for task in native.belonging_tasks:
            system = task.task_work_path.split('.')[1]
            spec = TaskSpec(
                id=f'iter{iteration}.{stage}.{task.task_work_path}',
                scope=f'iter{iteration}.{stage}.system{int(system)}',
                command=task.command, cwd=str(base/task.task_work_path),
                outlog=task.outlog, errlog=task.errlog,
                contract={'forward_files':list(task.forward_files),
                          'backward_files':list(task.backward_files),
                          'forward_common_files':list(bound['forward_common_files']),
                          'work_base':str(base), 'resources':copy.deepcopy(bound['mdata_resources']),
                          'machine':copy.deepcopy(bound['mdata_machine']), 'group_size':bound['group_size']})
            specs.append(spec)
        class CapturedSubmission:
            def run_submission(self, *a, **kw):
                if a or kw: raise RuntimeError('unsupported submission options')
                captured.extend(specs)
        return CapturedSubmission()
    run_module.make_submission = factory
    try: yield captured
    finally: run_module.make_submission = original


class OrderedSystemRelease:
    """DP-GEN-specific selection cursor, NOT part of the generic manager.

    select_and_make must checkpoint scientific state itself. This class does not
    provide atomicity across filesystem selection and the manager database.
    """
    def __init__(self, systems):
        self.systems = list(systems)
        self.completed = set()
        self.cursor = 0

    def on_completed(self, system, select_and_make, manager, fp_scope):
        if system not in self.systems: raise ValueError('unknown system')
        self.completed.add(system)
        while self.cursor < len(self.systems) and self.systems[self.cursor] in self.completed:
            sid = self.systems[self.cursor]
            manager.release_scope(fp_scope(sid), select_and_make(sid))
            self.cursor += 1
