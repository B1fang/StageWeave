"""Task capture at the native DP-GEN/DPDispatcher boundary. Use an isolated process."""
from contextlib import contextmanager
import hashlib
import importlib
import copy
import inspect
from dataclasses import replace
from pathlib import Path
from ...model.task import TaskSpec
from .launch import normalize_task_fields
from .scheduling import dpgen_task_attrs

RUN_SHA = 'a4c322638e977816a461741921f1e28b249cf7ef3a0efdeb8d9aaa7158b78fe7'
DISPATCHER_SHA = '05e7a2e4974ed17810e276fee407e48ceb4f5490f9be12da68506588e208b947'


def set_rank_relayout(task, enabled):
    """Return a TaskSpec whose MPI ranks may (``free``) or may not (``fixed``)
    be re-laid out across nodes.  Only explicit, distributed launcher
    topologies support it.  The contract keeps a provenance record; the
    scheduler reads only ``TaskSpec.relayout``."""
    contract = copy.deepcopy(task.contract or {})
    execution = contract.get('execution', {})
    supported = bool(execution.get('rank_relayout_supported', False))
    if enabled and not supported:
        raise ValueError(f'task {task.id} does not support rank relayout')
    execution['rank_relayout_enabled'] = bool(enabled)
    contract['execution'] = execution
    return replace(task, contract=contract, relayout='free' if enabled else 'fixed')


def check_version(run_module, submission_module):
    for module, expected in [(run_module, RUN_SHA), (submission_module, DISPATCHER_SHA)]:
        actual = hashlib.sha256(Path(inspect.getfile(module)).read_bytes()).hexdigest()
        if actual != expected: raise RuntimeError('unverified native source: '+actual)


@contextmanager
def capture_tasks(run_module, iteration, stage):
    """Keep native Task construction; replace execution only.

    ``run_submission`` of the captured submission calls DPDispatcher's native
    ``generate_jobs()`` (which executes ``random.seed(42)`` and a shuffle on
    the process-global ``random``) so the global RNG side effect of a native
    submission is reproduced, but nothing is launched.  Scientific decisions do
    not use the global stream: they are bound to adapter-owned streams by
    ``adapters.dpgen.rng``.  Exact equality of the *global* ``random`` index
    with a native run is NOT guaranteed (per-System capture calls
    ``generate_jobs`` once per System instead of once per stage; see
    experiments/p5/docs/p5f_final_boundary_audit.md).

    Must run in a dedicated adapter worker; not thread-safe.
    """
    if stage not in {"train", "md", "fp"}:
        raise ValueError("supported capture stages are Train/MD/FP")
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
            # Model-deviation/FP tasks carry a system component in their native
            # task path (task.<system>.<counter>).  Train tasks are
            # task.<model> and form one sealed scope after make_train has
            # produced all model tasks.
            parts = task.task_work_path.split('.')
            system = parts[1] if len(parts) > 2 else None
            if stage == "train":
                task_id = f'iter{iteration}.train.{task.task_work_path}'
                scope = f'iter{iteration}.train'
            else:
                if system is None:
                    raise RuntimeError('native task path lacks system: '+task.task_work_path)
                task_id = f'iter{iteration}.{stage}.{task.task_work_path}'
                scope = f'iter{iteration}.{stage}.system{int(system)}'
            task_resources = copy.deepcopy(bound['mdata_resources'])
            analysis, normalized = normalize_task_fields(task.command, task_resources)
            execution_contract = normalized.pop('execution')
            # Keep the scientific contract separate from the stage/job budget.
            # The Core never interprets these fields; Runtime uses the native
            # WorkDir and file lists exactly as captured at make_submission.
            template = {
                'train': 'dpgen_train_serial_v1',
                'md': 'dpgen_lammps_restart_v1',
                'fp': 'dpgen_abacus_direct_v1',
            }[stage]
            execution_contract['task_request_source'] = (
                'explicit_command' if analysis.status == 'resolved'
                else 'submission_budget_only')
            execution_contract['template'] = template
            execution_contract['rank_relayout_supported'] = bool(
                analysis.status == 'resolved' and analysis.distributed)
            execution_contract['rank_relayout_enabled'] = False
            if analysis.status == 'resolved':
                execution_contract['baseline_layout'] = {
                    'nodes': analysis.nodes,
                    'ranks_per_node': analysis.ranks_per_node,
                    'total_ranks': analysis.total_ranks,
                    'cpus_per_rank': analysis.cpus_per_rank,
                }
            execution_contract['provenance'] = {
                'command': 'dpgen_task.command',
                'workdir': 'dpgen_make_submission.work_path+task_work_path',
                'io': 'dpgen_make_submission.forward_backward_files',
                'resources': 'dpgen_make_submission.mdata_resources',
                'status': analysis.status,
            }
            spec = TaskSpec(
                id=task_id,
                scope=scope,
                command=task.command, cwd=str(base/task.task_work_path),
                outlog=task.outlog, errlog=task.errlog,
                contract={'forward_files':list(task.forward_files),
                          'backward_files':list(task.backward_files),
                          'forward_common_files':list(bound['forward_common_files']),
                          'work_base':str(base), 'resources':task_resources,
                          'machine':copy.deepcopy(bound['mdata_machine']),
                          'group_size':bound['group_size'],
                          'execution':execution_contract,
                          'scientific': {
                              'original_command': task.command,
                              'workdir': str(base/task.task_work_path),
                              'io': {
                                  'forward_common': list(bound['forward_common_files']),
                                  'forward': list(task.forward_files),
                                  'backward': list(task.backward_files),
                              },
                              'atomic': True,
                          },
                          'resource_context': {
                              'stage_budget': copy.deepcopy(execution_contract['stage_budget']),
                              'group_size': bound['group_size'],
                              'para_deg': execution_contract['stage_budget'].get('para_deg'),
                              'task_request_source': execution_contract['task_request_source'],
                          }},
                attrs=dpgen_task_attrs(stage, base/task.task_work_path, task_resources,
                                       None if stage == 'train' else system),
                relayout='fixed',
                **normalized)
            specs.append(spec)
        class CapturedSubmission:
            def run_submission(self, *a, **kw):
                if a or kw: raise RuntimeError('unsupported submission options')
                # Native DPDispatcher performs job generation inside
                # run_submission.  Reproduce that control-plane/RNG side
                # effect before suppressing the actual launch.
                if hasattr(native, 'generate_jobs'):
                    native.generate_jobs()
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
