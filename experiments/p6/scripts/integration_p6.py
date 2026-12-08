"""P6: two-node DP-GEN iterations with a heterogeneous, realistic Task mix.

Compared with P5-E the workload is parameterized and heterogeneous:

* ``P6_MODELS`` Train Tasks (1 DCU each), realistic DeePMD network size;
* MD over several Si supercells (``P6_SYSTEMS``: ``AxBxC:scale`` items of
  the P0 Si2 primitive cell) x ``P6_TEMPS``; 1 DCU each;
* FP: ABACUS PW SCF with a *real MPI launcher* (``srun -n P6_FP_RANKS``),
  identical for the native reference and StageWeave.  StageWeave may relay
  out its ranks across the two nodes (``SW_RELAYOUT=1``).

Cases run back to back in one allocation (``P6_CASES``, e.g.
``native,fifo,joint``).  StageWeave cases use the generic engine with a
policy chosen by name from the registry.  Each case runs ``P6_ITERS`` full
DP-GEN iterations; iteration k+1 trains on the labels of iteration k, so the
scientific RNG streams are exercised across iterations.  ``native`` binds the
same streams (Controlled Baseline).
"""
import hashlib, json, os, pickle, random, re, shutil, subprocess, sys, time
from dataclasses import asdict, replace
from pathlib import Path
import numpy as np
import dpdata
from taskbridge.adapters.dpdispatcher import DispatcherStaging
from taskbridge.adapters.dpgen import set_rank_relayout
from taskbridge.model import Resources, TaskSpec
from taskbridge.runtime import AllocationResources, MultiNodeSlurmRuntime
from taskbridge.scheduling import EMAPredictor, EventDrivenScheduler, NodeLedger, Scheduler, make_policy
from taskbridge.state import DependencyManager, DynamicGraph

ROOT = Path(os.environ['P6_ROOT']); RUN = Path(os.environ['P6_RUN'])
P0 = Path('/public/home/scnethpc26111/stageweave-p0-20261116/gpu_closure_1145823/case')
P2_DATA16 = Path('/public/home/scnethpc26111/stageweave_p2/inputs/data16')
WORKER = ROOT / 'scripts/control.py'; TASK_EXEC = ROOT / 'scripts/task_exec_p6.sh'
ABACUS = ROOT / 'abacus_mpi/bin/abacus_mpi.sh'

def env_list(name, default):
    return [x.strip() for x in os.environ.get(name, default).split(',') if x.strip()]

MODELS = int(os.environ.get('P6_MODELS', '2'))
TRAIN_STEPS = int(os.environ.get('P6_TRAIN_STEPS', '200'))
SYSTEMS = env_list('P6_SYSTEMS', '2x2x2:1.00,2x2x4:1.00,3x3x3:1.00')
TEMPS = [float(x) for x in env_list('P6_TEMPS', '300,900')]
NSTEPS = int(os.environ.get('P6_NSTEPS', '500'))
TRJ_FREQ = int(os.environ.get('P6_TRJ_FREQ', '50'))
FP_MAX = int(os.environ.get('P6_FP_MAX', '2'))
FP_RANKS = int(os.environ.get('P6_FP_RANKS', '8'))
FP_MEM_GIB = int(os.environ.get('P6_FP_MEM_GIB', str(2 * FP_RANKS)))
ITERS = int(os.environ.get('P6_ITERS', '2'))
# Native DPDispatcher resubmits failed jobs (default retry_count 3); give StageWeave
# one retry so a rare MPI startup failure (job 1376304) is handled alike.  Every
# attempt is recorded in lifecycle.jsonl.
MAX_RETRIES = int(os.environ.get('P6_MAX_RETRIES', '1'))
TRAIN_RES = Resources(8, 24576, 1)
MD_RES = Resources(4, 16384, 1)
N_SYSTEMS = len(SYSTEMS)

def atomic(path, value):
    tmp = path.with_suffix('.writing'); tmp.write_text(json.dumps(value, indent=2)); tmp.replace(path)

def event(case, kind, **values):
    with (case / 'adapter_events.jsonl').open('a') as f:
        f.write(json.dumps({'time': time.time(), 'kind': kind, **values}) + '\n')

def op(case, mode, state, out=None, it=0):
    event(case, 'operation_start', mode=mode, iteration=it)
    args = [sys.executable, str(WORKER), mode, str(case / f'config.iter{it}.json'), str(state)]
    if out: args.append(str(out))
    with (case / f'{mode}.iter{it}.controller.log').open('w') as log:
        subprocess.run(args, cwd=case, stdout=log, stderr=subprocess.STDOUT, check=True)
    event(case, 'operation_complete', mode=mode, iteration=it)

def it_dir(it):
    return f'iter.{it:06d}'

def write_native_wrappers(case):
    """Native DPDispatcher Shell commands: one Slurm Step per Task with the
    same per-Task resources StageWeave reserves."""
    bindir = case / 'bin'; bindir.mkdir()
    for kind, res, mode in (('train', TRAIN_RES, 'train_native'), ('model_devi', MD_RES, 'md')):
        (bindir / kind).write_text(
            '#!/bin/bash\nset -euo pipefail\n'
            f'exec srun --exclusive --exact --mpi=none -N1 -n1 -c{res.cpus} --mem={res.memory_mib}M '
            f'--gres=dcu:{res.dcus} --cpu-bind=cores bash "$SW_GPU_STAGE/gpu_container_exec.sh" '
            f'bash {TASK_EXEC} {mode} "$@"\n')
        (bindir / kind).chmod(0o755)
    return bindir

def fp_command():
    return (f'srun --exclusive --exact -n {FP_RANKS} -c 1 --mem-per-cpu={FP_MEM_GIB * 1024 // FP_RANKS}M '
            f'--gres=none --mpi=pmix --cpu-bind=cores bash {ABACUS}')

def build_systems(case):
    base = dpdata.System(str(P0 / 'initial'), fmt='deepmd/npy')[0]
    meta = []
    for i, item in enumerate(SYSTEMS):
        shape, scale = item.split(':')
        reps = tuple(int(x) for x in shape.split('x'))
        system = base.replicate(reps)
        system.data['coords'] = system.data['coords'] * float(scale)
        system.data['cells'] = system.data['cells'] * float(scale)
        system.to_vasp_poscar(str(case / f'POSCAR{i}'))
        meta.append({'index': i, 'replicate': reps, 'scale': float(scale), 'atoms': system.get_natoms()})
    return meta

def prepare(case, native):
    case.mkdir(parents=True); old = Path.cwd(); os.chdir(case)
    try:
        init = case / 'init'; init.mkdir()
        shutil.copytree(P0 / 'initial', init / 'Si2')
        shutil.copytree(P2_DATA16, init / 'Si16')
        systems = build_systems(case)
        j = json.loads((P0 / 'param.json').read_text())
        j.update(numb_models=MODELS, init_data_prefix=str(init), init_data_sys=['Si2', 'Si16'],
                 init_batch_size=[1, 1], sys_batch_size=[1] * N_SYSTEMS,
                 sys_configs_prefix=str(case), sys_configs=[[f'POSCAR{i}'] for i in range(N_SYSTEMS)],
                 fp_pp_path=str(P0 / 'pseudo'), fp_task_min=1, fp_task_max=FP_MAX,
                 model_devi_f_trust_lo=0.0, model_devi_f_trust_hi=1.0e5)
        t = j['default_training_param']
        # Realistic DeePMD size so MD cost actually scales with system size.
        t['model']['descriptor'].update(rcut=5.0, rcut_smth=0.5, sel=[48], neuron=[25, 50, 100], axis_neuron=12)
        t['model']['fitting_net'].update(neuron=[240, 240, 240])
        t['learning_rate'].update(start_lr=1e-3, stop_lr=3.51e-8, decay_steps=max(1, TRAIN_STEPS // 20))
        t['training'].update(numb_steps=TRAIN_STEPS, disp_freq=max(1, TRAIN_STEPS // 20),
                             save_freq=TRAIN_STEPS)
        j['model_devi_jobs'] = [dict(sys_idx=list(range(N_SYSTEMS)), temps=TEMPS, nsteps=NSTEPS,
                                     trj_freq=TRJ_FREQ, ensemble='nvt') for _ in range(ITERS)]
        fp = dict(j['user_fp_params']); fp.pop('nbands', None)
        fp.update(device='cpu', scf_nmax=100)
        j['user_fp_params'] = fp
        m = json.loads((P0 / 'machine.json').read_text())
        m.pop('model_devi_user_backward_files', None); m.pop('fp_user_backward_files', None)
        bindir = write_native_wrappers(case) if native else None
        for kind, res in (('train', TRAIN_RES), ('model_devi', MD_RES)):
            m[kind]['resources'].update(cpu_per_node=res.cpus, gpu_per_node=res.dcus, para_deg=1,
                                        group_size=1, memory_size=res.memory_mib // 1024)
            m[kind]['machine']['remote_root'] = str(case / 'dispatcher' / kind)
            if native:
                m[kind]['command'] = str(bindir / kind)
            else:
                mode = 'train' if kind == 'train' else 'md'
                m[kind]['command'] = 'bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash ' + str(TASK_EXEC) + ' ' + mode
        m['fp']['resources'].update(number_node=2, cpu_per_node=FP_RANKS, gpu_per_node=0, para_deg=1,
                                    group_size=1, memory_size=FP_MEM_GIB)
        m['fp']['machine']['remote_root'] = str(case / 'dispatcher' / 'fp')
        m['fp']['command'] = fp_command()
        seed = int(os.environ.get('SW_SCIENTIFIC_MASTER_SEED', '20261119'))
        for it in range(ITERS):
            (case / f'config.iter{it}.json').write_text(json.dumps(
                {'jdata': j, 'mdata': m, 'iteration': it, 'scientific_rng': {'master_seed': seed},
                 'p6_workload': {'systems': systems, 'temps': TEMPS, 'nsteps': NSTEPS, 'trj_freq': TRJ_FREQ,
                                 'models': MODELS, 'train_steps': TRAIN_STEPS, 'fp_max': FP_MAX,
                                 'fp_ranks': FP_RANKS, 'fp_mem_gib': FP_MEM_GIB, 'iterations': ITERS}},
                indent=2))
        random.seed(seed); np.random.seed(seed)
        with (case / 'rng.initial.pkl').open('wb') as f: pickle.dump((random.getstate(), np.random.get_state()), f)
    finally: os.chdir(old)

def validate(task):
    p = Path(task.cwd); kind = (task.attrs or {}).get('kind')
    if kind == 'train':
        assert (p / 'lcurve.out').is_file() and (p / 'lcurve.out').stat().st_size > 0
        assert (p / 'frozen_model.pth').is_file() and (p / 'frozen_model.pth').stat().st_size > 0
    elif kind == 'md':
        log_path = p / 'output.log'
        if not log_path.is_file(): log_path = p / 'model_devi.log'
        assert 'Loop time of' in log_path.read_text(errors='ignore')
        values = np.loadtxt(p / 'model_devi.out'); assert np.isfinite(values).all()
        assert int(values[-1, 0]) == NSTEPS
    elif kind == 'fp':
        raw = (p / 'OUT.ABACUS/running_scf.log').read_text(errors='ignore').lower()
        assert 'convergence' in raw
        labels = dpdata.LabeledSystem(str(p), fmt='abacus/scf'); assert len(labels) == 1
        for key in ('coords', 'cells', 'energies', 'forces', 'virials'): assert np.isfinite(labels.data[key]).all()
    else:
        raise AssertionError('Task without application kind: ' + task.id)
    return True

def request(task):
    kind = (task.attrs or {}).get('kind')
    if kind == 'train': return TRAIN_RES
    if kind == 'md': return MD_RES
    raise ValueError('FP Tasks must carry an explicit MPI topology: ' + task.id)

def source_version():
    digest = hashlib.sha256()
    core = sorted(p for p in (ROOT / 'taskbridge').rglob('*.py') if 'tests' not in p.parts)
    for path in core + sorted((ROOT / 'scripts').glob('*.py')) + sorted((ROOT / 'scripts').glob('*.sh')):
        digest.update(str(path.relative_to(ROOT)).encode()); digest.update(path.read_bytes())
    return {'source_sha256': digest.hexdigest()}

def merge_fp(case, it, views):
    merged = case / it_dir(it) / '02.fp'; merged.mkdir()
    for view in views:
        for src in (view / it_dir(it) / '02.fp').iterdir():
            dst = merged / src.name
            if src.is_dir(): shutil.copytree(src, dst, symlinks=False)
            else: shutil.copyfile(src, dst)

def make_view(case, it, sid):
    """Per-System view of iteration ``it`` in which Select runs for one System."""
    view = case / 'system_views' / f'iter{it}' / f'{sid:03d}'
    mdpath = view / it_dir(it) / '01.model_devi'; mdpath.mkdir(parents=True)
    source = case / it_dir(it) / '01.model_devi'
    for n in ['cur_job.json'] + [p.name for p in source.glob('graph.*.pth')]:
        shutil.copy2(source / n, mdpath / n)
    for t in source.glob(f'task.{sid:03d}.*'): shutil.copytree(t, mdpath / t.name, symlinks=False)
    cfg = json.loads((case / f'config.iter{it}.json').read_text())
    for k in ('train', 'model_devi', 'fp'): cfg['mdata'][k]['machine']['remote_root'] = str(view / 'dispatcher' / k)
    (view / f'config.iter{it}.json').write_text(json.dumps(cfg, indent=2))
    return view

def load_capture(case, name, it):
    """Read the worker's capture file and keep a per-iteration copy as evidence."""
    src = case / name; dst = case / name.replace('.json', f'.iter{it}.json'); shutil.copyfile(src, dst)
    return [TaskSpec(**x) for x in json.loads(dst.read_text())]

def run_stageweave(case, policy_name, relayout):
    manager = DependencyManager(case / 'manager.sqlite'); graph = DynamicGraph(manager)
    # SW_REQUIRE_EXCLUSIVE=1: refuse shared nodes (other tenants contaminate timings).
    allocation = AllocationResources.from_environment(
        require_exclusive=os.environ.get('SW_REQUIRE_EXCLUSIVE') == '1')
    (case / 'allocation_resources.json').write_text(json.dumps(allocation.as_dict(), indent=2))
    ledger = NodeLedger(allocation, request)
    runtime = MultiNodeSlurmRuntime(case / 'runtime', os.environ['SLURM_JOB_ID'], staging=DispatcherStaging())
    predictor = EMAPredictor(None, case / 'eta_errors.jsonl', online=True)
    policy = make_policy(policy_name, predictor=predictor)
    scheduler = Scheduler(manager, runtime, ledger, policy, validate, case / 'lifecycle.jsonl', graph=graph,
                          max_retries=MAX_RETRIES)
    runtime.record_initialization(ledger.capacity, case / 'runtime_initialization.json', strategy=policy_name,
                                  scheduler_name=f'Scheduler[{policy.name}]', eta_enabled=True,
                                  source_version=source_version())
    event(case, 'runtime_initialized', policy=policy.name, relayout=relayout,
          capacity=asdict(ledger.capacity), nodes=[n.name for n in allocation.nodes])
    loop = EventDrivenScheduler(scheduler, graph, fallback_seconds=.2, journal=case / 'event_epochs.jsonl')
    loop.publish('WORKFLOW_STARTED', case.name)
    cursor = 0; state = case / 'rng.initial.pkl'
    try:
        for it in range(ITERS):
            out = case / f'rng.iter{it}.after_make_train.pkl'; op(case, 'make_train', state, out, it); state = out
            out = case / f'rng.iter{it}.after_train.pkl'; op(case, 'capture_train', state, out, it); state = out
            train = load_capture(case, 'capture_train.json', it)
            assert len(train) == MODELS and len({x.id for x in train}) == MODELS
            for t in train: manager.submit_task(t)
            manager.seal_scope(f'iter{it}.train')
            for sid in range(N_SYSTEMS): graph.declare_future_scope(f'iter{it}.md.system{sid}', [f'iter{it}.train'], 'md')
            for sid in range(N_SYSTEMS): graph.declare_future_scope(f'iter{it}.fp.system{sid}', [f'iter{it}.md.system{sid}'], 'fp')
            event(case, 'iteration_started', iteration=it, train=[t.id for t in train])
            loop.publish('ITERATION_STARTED', f'iter{it}')
            train_released = False; md_released = set(); fp_released = set(); views = []
            while True:
                loop.step(); graph.refresh()
                for seq, kind, subject in manager.events_after(cursor):
                    event(case, 'manager_event', sequence=seq, event=kind, subject=subject); cursor = seq
                done = {(k, s) for _, k, s in manager.events_after()}
                if not train_released and ('scope_completed', f'iter{it}.train') in done:
                    train_released = True
                    op(case, 'post_train', state, state, it)
                    op(case, 'make_md', state, state, it)
                    out = case / f'rng.iter{it}.after_md.pkl'; op(case, 'capture_md', state, out, it); state = out
                    md = load_capture(case, 'capture_md.json', it)
                    assert len(md) == N_SYSTEMS * len(TEMPS), len(md)
                    by_scope = {sid: [] for sid in range(N_SYSTEMS)}
                    for t in md: by_scope[int(t.scope.rsplit('system', 1)[1])].append(t)
                    for sid, tasks in by_scope.items():
                        graph.expand_scope(f'iter{it}.md.system{sid}', tasks); graph.seal_scope(f'iter{it}.md.system{sid}')
                    event(case, 'md_registered', iteration=it, tasks=[t.id for t in md])
                completed_md = {int(s.rsplit('system', 1)[1]) for k, s in done
                                if k == 'scope_completed' and s.startswith(f'iter{it}.md.system')}
                # Select in completion order (any order is scientifically equivalent:
                # each System has its own stream, see test_dpgen_order_invariance).
                for sid in sorted(completed_md - md_released):
                    md_released.add(sid); view = make_view(case, it, sid)
                    out = case / f'rng.iter{it}.after_select_{sid}.pkl'; op(view, 'select', state, out, it); state = out
                    op(view, 'capture_fp', state, None, it)
                    fp = [TaskSpec(**x) for x in json.loads((view / 'capture_fp.json').read_text())]
                    if relayout: fp = [set_rank_relayout(t, True) for t in fp]
                    graph.expand_scope(f'iter{it}.fp.system{sid}', fp); graph.seal_scope(f'iter{it}.fp.system{sid}')
                    event(case, 'fp_registered', iteration=it, system=sid, tasks=[t.id for t in fp],
                          attrs={t.id: t.attrs for t in fp}); fp_released.add(sid); views.append(view)
                if (train_released and len(fp_released) == N_SYSTEMS
                        and not scheduler.active and not manager.ready_tasks()):
                    break
                time.sleep(.2)
            merge_fp(case, it, views)
            out = case / f'rng.iter{it}.final.pkl'; op(case, 'post_fp', state, out, it); state = out
            event(case, 'iteration_completed', iteration=it)
        (case / 'accepted.json').write_text(json.dumps({'passed': True, 'policy': policy.name, 'relayout': relayout,
                                                        'iterations': ITERS, 'tasks': len(manager.task_rows())}, indent=2))
    finally:
        for h in scheduler.active.values(): h['process'].terminate()
        for h in scheduler.active.values():
            try: h['process'].wait(timeout=15)
            except subprocess.TimeoutExpired: h['process'].kill(); h['process'].wait()
            h['log'].close()
        loop.stop(); loop.executor.shutdown(wait=True); manager.db.close()

def run_native(case):
    """Controlled Baseline: native DPDispatcher execution of every Task, with the
    adapter's scientific decision boundaries.  Select runs once per System (in
    System index order) on that System's own stream, exactly the decision the
    StageWeave cases make in completion order; DP-GEN's single ``make_fp``
    over all Systems would draw every System from one shared stream instead."""
    state = case / 'rng.initial.pkl'
    def step(mode, name):
        nonlocal state
        out = case / f'rng.iter{it}.{name}.pkl'; op(case, mode, state, out, it); state = out
    for it in range(ITERS):
        event(case, 'iteration_started', iteration=it)
        for mode, name in [('make_train', 'after_make_train'), ('train', 'after_train'),
                           ('post_train', 'after_post_train'), ('make_md', 'after_make_md'),
                           ('md', 'after_md')]:
            step(mode, name)
        views = []
        for sid in range(N_SYSTEMS):
            view = make_view(case, it, sid)
            out = case / f'rng.iter{it}.after_select_{sid}.pkl'; op(view, 'select', state, out, it); state = out
            views.append(view)
        merge_fp(case, it, views)
        step('fp', 'after_fp'); step('post_fp', 'final')
        assert (case / it_dir(it) / '02.fp').exists()
        event(case, 'iteration_completed', iteration=it)
    (case / 'accepted.json').write_text(json.dumps({'passed': True, 'backend': 'native_dpdispatcher',
                                                    'select': 'per_system_streams', 'iterations': ITERS}, indent=2))

CASES = {'native': (None, False), 'fifo': ('fifo', False), 'lpt': ('lpt', False),
         'joint': ('joint', True), 'joint_norelayout': ('joint', False), 'fifo_relayout': ('fifo', True)}

def main():
    results = {}
    for name in env_list('P6_CASES', 'native,fifo,joint'):
        policy, relayout = CASES[name]
        case = RUN / name; started = time.time()
        try:
            prepare(case, native=policy is None)
            run_native(case) if policy is None else run_stageweave(case, policy, relayout)
            results[name] = {'passed': True, 'wall_s': time.time() - started}
        except Exception as error:
            results[name] = {'passed': False, 'wall_s': time.time() - started, 'error': repr(error)}
            import traceback; (case.parent / f'{name}.traceback.txt').write_text(traceback.format_exc())
        atomic(RUN / 'cases.json', results)
    print(json.dumps(results, indent=2))
    sys.exit(0 if all(r['passed'] for r in results.values()) else 1)

if __name__ == '__main__': main()
