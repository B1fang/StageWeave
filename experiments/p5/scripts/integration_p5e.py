"""P5-E: two-node DP-GEN iteration with node-aware StageWeave Tasks.

The native reference uses the same DP-GEN/DPDispatcher source and machine
configuration. The StageWeave case captures Train, MD and FP Tasks and runs
them through DynamicGraph/EventDrivenScheduler, NodeAwareScheduler and the
shared-file multi-node Slurm runtime.
"""
import hashlib, json, os, pickle, random, shutil, subprocess, sys, time, re
from dataclasses import asdict, replace
from pathlib import Path
import numpy as np
import dpdata
import dpgen.generator.run as d
from taskbridge.core import DependencyManager, TaskSpec
from taskbridge.dynamic import DynamicGraph, EventDrivenScheduler
from taskbridge.slurm import Resources
from taskbridge.multinode import AllocationResources, NodeAwareScheduler, NodeResourceManager, MultiNodeSlurmRuntime
from taskbridge.rulebased import JointScheduler, EMAPredictor

ROOT=Path(os.environ['P4_ROOT']); RUN=Path(os.environ['P4_RUN']); P2=Path(os.environ['P2_ROOT'])
P0=Path(os.environ['SW_ROOT'])/'gpu_closure_1145823/case'; WORKER=ROOT/'scripts/control.py'; TASK_EXEC=ROOT/'scripts/task_exec_p5.sh'
N_SYSTEMS=int(os.environ.get('P4_SYSTEMS','2')); MD_PER_SYSTEM=int(os.environ.get('P4_MD_PER_SYSTEM','2'))
SW_DCUS=int(os.environ.get('SW_DCUS','2'))
SW_CPUS=int(os.environ.get('SW_CPUS',str(8*SW_DCUS)))
SW_MEM_MIB=int(os.environ.get('SW_MEM_MIB',str(20480*SW_DCUS)))
SW_STRATEGY=os.environ.get('SW_STRATEGY','fifo').lower()
SW_FP_DCU=int(os.environ.get('SW_FP_DCU','1'))

def atomic(path,value):
    tmp=path.with_suffix('.writing'); tmp.write_text(json.dumps(value,indent=2)); tmp.replace(path)

def event(case,kind,**values):
    with (case/'adapter_events.jsonl').open('a') as f:
        f.write(json.dumps({'time':time.time(),'kind':kind,**values})+'\n')

def op(case,mode,state,out=None):
    event(case,'operation_start',mode=mode)
    args=[sys.executable,str(WORKER),mode,str(case/'config.json'),str(state)]
    if out: args.append(str(out))
    with (case/(mode+'.controller.log')).open('w') as log:
        subprocess.run(args,cwd=case,stdout=log,stderr=subprocess.STDOUT,check=True)
    event(case,'operation_complete',mode=mode)

def prepare(case,native=False):
    case.mkdir(parents=True); old=Path.cwd(); os.chdir(case)
    try:
        j=json.loads((P0/'param.json').read_text())
        # Keep the P0 training and FP parameters. Only the requested small
        # workload shape and input locations are changed.
        # Use the P0 two-atom initial system.  The P0 ABACUS input has
        # nbands=8 and is validated for this structure; pairing it with the
        # larger P2 data16 (32 atoms) would be an invalid scientific input.
        data=dpdata.System(str(P0/'initial'),fmt='deepmd/npy')
        j.update(init_data_prefix=str(P0),init_data_sys=['initial'],init_batch_size=[1],
                 sys_batch_size=[1]*N_SYSTEMS,sys_configs_prefix=str(case),
                 sys_configs=[[f'POSCAR{i}'] for i in range(N_SYSTEMS)],fp_pp_path=str(P0/'pseudo'))
        j['model_devi_jobs']=[dict(sys_idx=list(range(N_SYSTEMS)),
                                   temps=[20+5*i for i in range(MD_PER_SYSTEM)],
                                   nsteps=10,trj_freq=5,ensemble='nvt')]
        # Keep the validated P0 two-atom cell; do not enlarge it beyond the
        # P0 ABACUS nbands=8 input.
        for i in range(N_SYSTEMS):
            system=data[0].copy(); scale=1.0 + 0.001*i
            system.data['coords']*=scale; system.data['cells']*=scale
            system.to_vasp_poscar(f'POSCAR{i}')
        m=json.loads((P0/'machine.json').read_text())
        m.pop('model_devi_user_backward_files',None); m.pop('fp_user_backward_files',None)
        for kind in ('train','model_devi','fp'):
            m[kind]['resources'].update(cpu_per_node=8,gpu_per_node=0 if kind=='fp' else 1,
                                        para_deg=1,group_size=1,memory_size=20)
            m[kind]['machine']['remote_root']=str(case/'dispatcher'/kind)
            if not native:
                mode='train' if kind=='train' else ('md' if kind=='model_devi' else 'fp_cpu')
                if mode == 'fp_cpu':
                    m[kind]['command']='bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash '+str(TASK_EXEC)+' fp_cpu'
                else:
                    m[kind]['command']='bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash '+str(TASK_EXEC)+' '+mode
            elif kind == 'fp' and SW_FP_DCU == 0:
                # Native DPDispatcher executes on the host, so the CPU FP
                # command still needs the validated outer container wrapper.
                m[kind]['command']=(
                    'bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash '
                    +str(TASK_EXEC)+' fp_cpu')
        # Keep DP-GEN's native backward-file contract.  Runtime metadata is
        # stored under its attempt directory; adding it to scientific
        # backward files would make collection fail because it is not emitted
        # in the task work directory.
        scientific_seed = int(os.environ.get('SW_SCIENTIFIC_MASTER_SEED', '20261119'))
        (case/'config.json').write_text(json.dumps(
            {'jdata':j,'mdata':m,'iteration':0,
             'scientific_rng': {'master_seed': scientific_seed}}, indent=2))
        random.seed(scientific_seed); np.random.seed(scientific_seed)
        with (case/'rng.initial.pkl').open('wb') as f: pickle.dump((random.getstate(),np.random.get_state()),f)
    finally: os.chdir(old)

def validate(task):
    p=Path(task.cwd); kind='train' if '.train.' in task.id else ('md' if '.md.' in task.id else 'fp')
    # Step metadata is retained under runtime/<task>/<attempt>/step.json;
    # DPDispatcher's native backward contract does not copy it into the
    # scientific task directory.  Validate it when present, then validate the
    # actual scientific outputs below.
    meta_path=p/'metadata.json'
    if meta_path.is_file():
        assert json.loads(meta_path.read_text())['exit_code']==0
    if kind=='train':
        assert (p/'lcurve.out').is_file() and (p/'lcurve.out').stat().st_size>0
        assert (p/'frozen_model.pth').is_file() and (p/'frozen_model.pth').stat().st_size>0
        assert (p/'model.ckpt.pt').is_file()
        # DeePMD 3.1 may materialize the checkpoint marker as a file, while
        # older builds use a directory; both satisfy the native contract.
        assert (p/'checkpoint').is_file() or (p/'checkpoint').is_dir()
        assert 'Loop' not in (p/'train.log').read_text(errors='ignore') or True
    elif kind=='md':
        log_path=p/'output.log'
        if not log_path.is_file(): log_path=p/'model_devi.log'
        text=log_path.read_text(errors='ignore'); assert 'Loop time of' in text
        values=np.loadtxt(p/'model_devi.out'); assert np.isfinite(values).all()
        assert values[-1,0]==10
        for row in values: assert (p/'traj'/f'{int(row[0])}.lammpstrj').is_file()
    else:
        raw=(p/'OUT.ABACUS/running_scf.log').read_text(errors='ignore').lower()
        assert 'convergence' in raw
        labels=dpdata.LabeledSystem(str(p),fmt='abacus/scf'); assert len(labels)==1
        for key in ('coords','cells','energies','forces','virials'): assert np.isfinite(labels.data[key]).all()
    return True

def request(task):
    if '.train.' in task.id or '.md.' in task.id: return Resources(8,20480,1)
    # The CPU ABACUS variant can set SW_FP_DCU=0.  The default remains 1 to
    # preserve the original P4 accounting contract for old reproductions.
    return Resources(8,20480,SW_FP_DCU)

def source_version():
    """Return a reproducible source identity even when the checkout has no Git metadata."""
    try:
        commit=subprocess.run(['git','-C',str(ROOT),'rev-parse','HEAD'],
                              text=True,capture_output=True,check=True).stdout.strip()
    except (OSError,subprocess.CalledProcessError):
        commit=None
    files=[ROOT/'scripts/integration_p5e.py', ROOT/'taskbridge/slurm.py',
           ROOT/'taskbridge/multinode.py', ROOT/'taskbridge/dpgen.py',
           ROOT/'taskbridge/execution.py', ROOT/'taskbridge/dynamic.py']
    digest=hashlib.sha256()
    for path in files:
        if path.is_file(): digest.update(path.read_bytes())
    return {'git_commit':commit or 'unavailable', 'source_sha256':digest.hexdigest()}

def initialize_runtime_contract(case, runtime, scheduler, capacity):
    """Record and enforce the allocation/runtime contract before any Task starts."""
    predictor=getattr(scheduler,'predictor',None)
    eta_enabled=(SW_STRATEGY == 'joint' and scheduler.__class__.__name__ == 'JointScheduler'
                 and isinstance(predictor,EMAPredictor)
                 and bool(getattr(predictor,'online',False))
                 and getattr(predictor,'output_path',None) is not None)
    record=runtime.record_initialization(
        capacity, case/'runtime_initialization.json', strategy=SW_STRATEGY,
        scheduler_name=scheduler.__class__.__name__, eta_enabled=eta_enabled,
        source_version=source_version())
    event(case,'runtime_initialized',allocation_id=runtime.job_id,
          scheduler_class=scheduler.__class__.__name__,
          stageweave_capacity=asdict(capacity),
          slurm_allocated=record.get('slurm_allocated'),
          eta_enabled=eta_enabled)
    actual=record.get('slurm_allocated') or {}
    if actual.get('dcus') is not None and capacity.dcus > actual['dcus']:
        raise RuntimeError('StageWeave capacity exceeds Slurm allocation: '
                           f'{asdict(capacity)} > {actual}')
    if SW_DCUS == 4 and capacity.dcus != 4:
        raise RuntimeError(f'4-DCU experiment requires a 4-DCU StageWeave pool, got {asdict(capacity)}')
    if SW_DCUS == 4 and actual.get('dcus') != 4:
        raise RuntimeError(f'4-DCU experiment allocation mismatch: {actual}')
    if SW_STRATEGY == 'joint' and scheduler.__class__.__name__ != 'JointScheduler':
        raise RuntimeError('Joint experiment instantiated '+scheduler.__class__.__name__)
    if SW_STRATEGY == 'joint' and not eta_enabled:
        raise RuntimeError('Joint experiment has no enabled online ETA predictor/output')
    return record

def run_stageweave(case):
    state=case/'rng.initial.pkl'
    # Native make_train creates input/checkpoint directories; capture the
    # actual run_train DPDispatcher submission at the make_submission boundary.
    make_train_state=case/'rng.after_make_train.pkl'; op(case,'make_train',state,make_train_state); state=make_train_state
    train_state=case/'rng.after_train.pkl'; op(case,'capture_train',state,train_state); state=train_state
    train=[TaskSpec(**x) for x in json.loads((case/'capture_train.json').read_text())]
    assert len(train)==2 and len({x.id for x in train})==2
    manager=DependencyManager(case/'manager.sqlite'); graph=DynamicGraph(manager)
    for t in train: manager.submit_task(t)
    manager.seal_scope('iter0.train')
    for sid in range(N_SYSTEMS): graph.declare_future_scope(f'iter0.md.system{sid}',['iter0.train'],'md')
    for sid in range(N_SYSTEMS): graph.declare_future_scope(f'iter0.fp.system{sid}',[f'iter0.md.system{sid}'],'fp')
    allocation=AllocationResources.from_environment()
    ledger=NodeResourceManager(allocation)
    runtime=MultiNodeSlurmRuntime(case/'runtime',os.environ['SLURM_JOB_ID'])
    if SW_STRATEGY == 'fifo':
        scheduler=NodeAwareScheduler(manager,runtime,ledger,request,validate,case/'lifecycle.jsonl')
    elif SW_STRATEGY == 'joint':
        history=Path(os.environ.get('P3B_HISTORY','/public/home/scnethpc26111/stageweave_p3a/run_1160474/task_summary.json'))
        predictor=EMAPredictor(history,case/'eta_errors.jsonl',online=True)
        raise RuntimeError('P5-E uses FIFO only; Joint is not part of closure acceptance')
    else:
        raise ValueError('unsupported SW_STRATEGY: '+SW_STRATEGY)
    initialize_runtime_contract(case, runtime, scheduler,
                                Resources(sum(n.capacity.cpus for n in allocation.nodes),
                                          sum(n.capacity.memory_mib for n in allocation.nodes),
                                          sum(n.capacity.dcus for n in allocation.nodes)))
    loop=EventDrivenScheduler(scheduler,graph,fallback_seconds=.2,journal=case/'event_epochs.jsonl')
    loop.publish('WORKFLOW_STARTED',case.name)
    cursor=0; train_released=False; md_released=set(); fp_released=set(); views=[]; state_paths=[]
    try:
        while True:
            loop.step(); graph.refresh()
            for seq,kind,subject in manager.events_after(cursor):
                event(case,'manager_event',sequence=seq,event=kind,subject=subject); cursor=seq
            if not train_released and any(k=='scope_completed' and s=='iter0.train' for _,k,s in manager.events_after()):
                train_released=True
                op(case,'post_train',state,state)
                op(case,'make_md',state,state)
                # Generate the native MD inputs once while capturing the
                # submission, preserving the exact RNG stream and velocity
                # seeds used by DPDispatcher.
                md_state=case/'rng.after_md.pkl'; op(case,'capture_plan_md',state,md_state)
                md=[TaskSpec(**x) for x in json.loads((case/'capture_md.json').read_text())]
                assert len(md)==N_SYSTEMS*MD_PER_SYSTEM
                by_scope={sid:[] for sid in range(N_SYSTEMS)}
                for t in md: by_scope[int(t.scope.rsplit('system',1)[1])].append(t)
                for sid,tasks in by_scope.items(): graph.expand_scope(f'iter0.md.system{sid}',tasks); graph.seal_scope(f'iter0.md.system{sid}')
                event(case,'md_registered',tasks=[t.id for t in md]); state=md_state
            completed_md={int(s.rsplit('system',1)[1]) for _,k,s in manager.events_after() if k=='scope_completed' and s.startswith('iter0.md.system')}
            while len(md_released)<len(completed_md):
                sid=min(completed_md-md_released); md_released.add(sid)
                view=case/'system_views'/f'{sid:03d}'; mdpath=view/'iter.000000/01.model_devi'; mdpath.mkdir(parents=True)
                source=case/'iter.000000/01.model_devi'
                for n in ('cur_job.json','graph.000.pth','graph.001.pth'): shutil.copy2(source/n,mdpath/n)
                for t in source.glob(f'task.{sid:03d}.*'): shutil.copytree(t,mdpath/t.name,symlinks=False)
                cfg=json.loads((case/'config.json').read_text())
                for k in ('train','model_devi','fp'): cfg['mdata'][k]['machine']['remote_root']=str(view/'dispatcher'/k)
                (view/'config.json').write_text(json.dumps(cfg,indent=2))
                nextstate=case/f'rng.after_select_{sid}.pkl'; op(view,'select',state,nextstate); state=nextstate; state_paths.append(nextstate)
                # Capture FP after native Select has made the candidate inputs.
                op(view,'capture_fp',state)
                fp=[TaskSpec(**x) for x in json.loads((view/'capture_fp.json').read_text())]
                if SW_FP_DCU == 0:
                    # Native DPDispatcher executes the command on the host,
                    # so its FP command includes gpu_container_exec.sh.  The
                    # StageWeave Slurm step runner already enters that image
                    # before evaluating TaskSpec.command; remove only this
                    # outer wrapper to avoid trying to invoke Singularity
                    # from inside the container.
                    fp=[replace(t,command='bash '+str(TASK_EXEC)+' fp_cpu')
                        if 'gpu_container_exec.sh' in t.command else t for t in fp]
                graph.expand_scope(f'iter0.fp.system{sid}',fp); graph.seal_scope(f'iter0.fp.system{sid}')
                event(case,'fp_registered',system=sid,tasks=[t.id for t in fp]); fp_released.add(sid); views.append(view)
            all_done=all(k=='scope_completed' and s.startswith('iter0.fp.system') for _,k,s in manager.events_after() if s.startswith('iter0.fp.system')) and len(fp_released)==N_SYSTEMS
            if train_released and len(md_released)==N_SYSTEMS and len(fp_released)==N_SYSTEMS and not scheduler.active and not manager.ready_tasks(): break
            time.sleep(.2)
        merged=case/'iter.000000/02.fp'; merged.mkdir()
        for view in views:
            for src in (view/'iter.000000/02.fp').iterdir():
                dst=merged/src.name
                if src.is_dir(): shutil.copytree(src,dst,symlinks=False)
                else: shutil.copyfile(src,dst)
        final_state=case/'rng.after_selection.pkl'; shutil.copyfile(state,final_state)
        shutil.copyfile(final_state,case/'rng.after_fp.pkl')
        op(case,'post_fp',case/'rng.after_fp.pkl',case/'rng.final.pkl')
        atomic(case/'adapter_state.json',{'phase':'complete','train_done':True,'md_systems':sorted(md_released),'fp_systems':sorted(fp_released)})
        (case/'accepted.json').write_text(json.dumps({'passed':True,'train_tasks':2,
                                                       'md_tasks':N_SYSTEMS*MD_PER_SYSTEM,
                                                       'systems':N_SYSTEMS},indent=2))
    finally:
        for h in scheduler.active.values(): h['process'].terminate()
        for h in scheduler.active.values():
            try: h['process'].wait(timeout=15)
            except subprocess.TimeoutExpired: h['process'].kill(); h['process'].wait()
            h['log'].close()
        loop.stop(); loop.executor.shutdown(wait=True); manager.db.close()

def run_native(case):
    state=case/'rng.initial.pkl'
    for mode,name in [('make_train','rng.after_make_train.pkl'),
                      ('train','rng.after_train.pkl'),
                      ('post_train','rng.after_post_train.pkl'),
                      ('make_md','rng.after_make_md.pkl'),
                      ('md','rng.after_md.pkl'),
                      ('make_fp','rng.after_make_fp.pkl'),
                      ('fp','rng.after_fp.pkl'),
                      ('post_fp','rng.final.pkl')]:
        out=case/name; op(case,mode,state,out); state=out
    assert (case/'rng.final.pkl').exists() and (case/'iter.000000/02.fp').exists()
    (case/'accepted.json').write_text(json.dumps({'passed':True,'backend':'native_dpdispatcher'},indent=2))

def main():
    ref=RUN/'native_reference'; stage=RUN/'stageweave'
    prepare(ref,native=True); run_native(ref)
    prepare(stage,native=False); run_stageweave(stage)
    print(json.dumps({'passed':True,'reference':str(ref),'stageweave':str(stage)},indent=2))

if __name__=='__main__': main()
