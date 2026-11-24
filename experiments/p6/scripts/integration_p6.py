"""P6: two-node DP-GEN iteration with a heterogeneous, realistic Task mix.

Compared with P5-E the workload is parameterized and heterogeneous:

* ``P6_MODELS`` Train Tasks (1 DCU each), realistic DeePMD network size;
* MD over several Si supercells (``P6_SYSTEMS``: ``AxBxC:scale`` items of
  the P0 Si2 primitive cell) x ``P6_TEMPS``; 1 DCU each;
* FP: ABACUS PW SCF with a *real MPI launcher* (``srun -n P6_FP_RANKS``),
  identical for the native reference and StageWeave.  StageWeave may relay
  out its ranks across the two nodes (``SW_RELAYOUT=1``).

Cases run back to back in one allocation (``P6_CASES``, e.g.
``native,fifo,joint``).  StageWeave cases use the generic engine with a
policy chosen by name from the registry.
"""
import hashlib, json, os, pickle, random, re, shutil, subprocess, sys, time
from dataclasses import asdict, replace
from pathlib import Path
import numpy as np
import dpdata
from taskbridge.core import DependencyManager, TaskSpec
from taskbridge.dynamic import DynamicGraph, EventDrivenScheduler
from taskbridge.engine import Scheduler
from taskbridge.ledger import NodeLedger
from taskbridge.multinode import AllocationResources, MultiNodeSlurmRuntime
from taskbridge.policy import make_policy
from taskbridge.resources import Resources
from taskbridge.rulebased import EMAPredictor
from taskbridge.dpgen import set_rank_relayout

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
TRAIN_RES = Resources(8, 24576, 1)
MD_RES = Resources(4, 16384, 1)
N_SYSTEMS = len(SYSTEMS)

def atomic(path, value):
    tmp = path.with_suffix('.writing'); tmp.write_text(json.dumps(value, indent=2)); tmp.replace(path)

def event(case, kind, **values):
    with (case / 'adapter_events.jsonl').open('a') as f:
        f.write(json.dumps({'time': time.time(), 'kind': kind, **values}) + '\n')

def op(case, mode, state, out=None):
    event(case, 'operation_start', mode=mode)
    args = [sys.executable, str(WORKER), mode, str(case / 'config.json'), str(state)]
    if out: args.append(str(out))
    with (case / (mode + '.controller.log')).open('w') as log:
        subprocess.run(args, cwd=case, stdout=log, stderr=subprocess.STDOUT, check=True)
    event(case, 'operation_complete', mode=mode)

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
                                     trj_freq=TRJ_FREQ, ensemble='nvt')]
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
        (case / 'config.json').write_text(json.dumps(
            {'jdata': j, 'mdata': m, 'iteration': 0, 'scientific_rng': {'master_seed': seed},
             'p6_workload': {'systems': systems, 'temps': TEMPS, 'nsteps': NSTEPS, 'trj_freq': TRJ_FREQ,
                             'models': MODELS, 'train_steps': TRAIN_STEPS, 'fp_max': FP_MAX,
                             'fp_ranks': FP_RANKS, 'fp_mem_gib': FP_MEM_GIB}}, indent=2))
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
    for path in sorted((ROOT / 'taskbridge').glob('*.py')) + [ROOT / 'scripts/integration_p6.py']:
        digest.update(path.name.encode()); digest.update(path.read_bytes())
    return {'source_sha256': digest.hexdigest()}

def run_stageweave(case, policy_name, relayout):
    state = case / 'rng.initial.pkl'
    make_train_state = case / 'rng.after_make_train.pkl'; op(case, 'make_train', state, make_train_state); state = make_train_state
    train_state = case / 'rng.after_train.pkl'; op(case, 'capture_train', state, train_state); state = train_state
    train = [TaskSpec(**x) for x in json.loads((case / 'capture_train.json').read_text())]
    assert len(train) == MODELS and len({x.id for x in train}) == MODELS
    manager = DependencyManager(case / 'manager.sqlite'); graph = DynamicGraph(manager)
    for t in train: manager.submit_task(t)
    manager.seal_scope('iter0.train')
    for sid in range(N_SYSTEMS): graph.declare_future_scope(f'iter0.md.system{sid}', ['iter0.train'], 'md')
    for sid in range(N_SYSTEMS): graph.declare_future_scope(f'iter0.fp.system{sid}', [f'iter0.md.system{sid}'], 'fp')
    allocation = AllocationResources.from_environment()
    (case / 'allocation_resources.json').write_text(json.dumps(allocation.as_dict(), indent=2))
    ledger = NodeLedger(allocation, request)
    runtime = MultiNodeSlurmRuntime(case / 'runtime', os.environ['SLURM_JOB_ID'])
    predictor = EMAPredictor(None, case / 'eta_errors.jsonl', online=True)
    policy = make_policy(policy_name, predictor=predictor)
    scheduler = Scheduler(manager, runtime, ledger, policy, validate, case / 'lifecycle.jsonl', graph=graph)
    runtime.record_initialization(ledger.capacity, case / 'runtime_initialization.json', strategy=policy_name,
                                  scheduler_name=f'Scheduler[{policy.name}]', eta_enabled=True,
                                  source_version=source_version())
    event(case, 'runtime_initialized', policy=policy.name, relayout=relayout,
          capacity=asdict(ledger.capacity), nodes=[n.name for n in allocation.nodes])
    loop = EventDrivenScheduler(scheduler, graph, fallback_seconds=.2, journal=case / 'event_epochs.jsonl')
    loop.publish('WORKFLOW_STARTED', case.name)
    cursor = 0; train_released = False; md_released = set(); fp_released = set(); views = []
    try:
        while True:
            loop.step(); graph.refresh()
            for seq, kind, subject in manager.events_after(cursor):
                event(case, 'manager_event', sequence=seq, event=kind, subject=subject); cursor = seq
            done = [(k, s) for _, k, s in manager.events_after()]
            if not train_released and ('scope_completed', 'iter0.train') in done:
                train_released = True
                op(case, 'post_train', state, state)
                op(case, 'make_md', state, state)
                md_state = case / 'rng.after_md.pkl'; op(case, 'capture_plan_md', state, md_state)
                md = [TaskSpec(**x) for x in json.loads((case / 'capture_md.json').read_text())]
                assert len(md) == N_SYSTEMS * len(TEMPS), len(md)
                by_scope = {sid: [] for sid in range(N_SYSTEMS)}
                for t in md: by_scope[int(t.scope.rsplit('system', 1)[1])].append(t)
                for sid, tasks in by_scope.items():
                    graph.expand_scope(f'iter0.md.system{sid}', tasks); graph.seal_scope(f'iter0.md.system{sid}')
                event(case, 'md_registered', tasks=[t.id for t in md]); state = md_state
            completed_md = {int(s.rsplit('system', 1)[1]) for k, s in done
                            if k == 'scope_completed' and s.startswith('iter0.md.system')}
            while len(md_released) < len(completed_md):
                sid = min(completed_md - md_released); md_released.add(sid)
                view = case / 'system_views' / f'{sid:03d}'; mdpath = view / 'iter.000000/01.model_devi'; mdpath.mkdir(parents=True)
                source = case / 'iter.000000/01.model_devi'
                for n in ['cur_job.json'] + [p.name for p in source.glob('graph.*.pth')]:
                    shutil.copy2(source / n, mdpath / n)
                for t in source.glob(f'task.{sid:03d}.*'): shutil.copytree(t, mdpath / t.name, symlinks=False)
                cfg = json.loads((case / 'config.json').read_text())
                for k in ('train', 'model_devi', 'fp'): cfg['mdata'][k]['machine']['remote_root'] = str(view / 'dispatcher' / k)
                (view / 'config.json').write_text(json.dumps(cfg, indent=2))
                nextstate = case / f'rng.after_select_{sid}.pkl'; op(view, 'select', state, nextstate); state = nextstate
                op(view, 'capture_fp', state)
                fp = [TaskSpec(**x) for x in json.loads((view / 'capture_fp.json').read_text())]
                if relayout:
                    fp = [set_rank_relayout(t, True) for t in fp]
                graph.expand_scope(f'iter0.fp.system{sid}', fp); graph.seal_scope(f'iter0.fp.system{sid}')
                event(case, 'fp_registered', system=sid, tasks=[t.id for t in fp],
                      attrs={t.id: t.attrs for t in fp}); fp_released.add(sid); views.append(view)
            if (train_released and len(md_released) == N_SYSTEMS and len(fp_released) == N_SYSTEMS
                    and not scheduler.active and not manager.ready_tasks()):
                break
            time.sleep(.2)
        merged = case / 'iter.000000/02.fp'; merged.mkdir()
        for view in views:
            for src in (view / 'iter.000000/02.fp').iterdir():
                dst = merged / src.name
                if src.is_dir(): shutil.copytree(src, dst, symlinks=False)
                else: shutil.copyfile(src, dst)
        shutil.copyfile(state, case / 'rng.after_fp.pkl')
        op(case, 'post_fp', case / 'rng.after_fp.pkl', case / 'rng.final.pkl')
        (case / 'accepted.json').write_text(json.dumps({'passed': True, 'policy': policy.name, 'relayout': relayout,
                                                        'tasks': len(manager.task_rows())}, indent=2))
    finally:
        for h in scheduler.active.values(): h['process'].terminate()
        for h in scheduler.active.values():
            try: h['process'].wait(timeout=15)
            except subprocess.TimeoutExpired: h['process'].kill(); h['process'].wait()
            h['log'].close()
        loop.stop(); loop.executor.shutdown(wait=True); manager.db.close()

def run_native(case):
    state = case / 'rng.initial.pkl'
    for mode, name in [('make_train', 'rng.after_make_train.pkl'), ('train', 'rng.after_train.pkl'),
                       ('post_train', 'rng.after_post_train.pkl'), ('make_md', 'rng.after_make_md.pkl'),
                       ('md', 'rng.after_md.pkl'), ('make_fp', 'rng.after_make_fp.pkl'),
                       ('fp', 'rng.after_fp.pkl'), ('post_fp', 'rng.final.pkl')]:
        out = case / name; op(case, mode, state, out); state = out
    assert (case / 'rng.final.pkl').exists() and (case / 'iter.000000/02.fp').exists()
    (case / 'accepted.json').write_text(json.dumps({'passed': True, 'backend': 'native_dpdispatcher'}, indent=2))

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
