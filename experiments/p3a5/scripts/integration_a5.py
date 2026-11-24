"""T1 -> T2 -> native reference -> Task-level dynamic T3. No optimizer."""
import json,os,pickle,random,shutil,subprocess,sys,time,re
from dataclasses import asdict
from pathlib import Path
import numpy as np,dpdata
import dpgen.generator.run as d
from taskbridge.core import DependencyManager,TaskSpec
from taskbridge.slurm import FIFOScheduler,SlurmRuntime,Resources
from taskbridge.dynamic import DynamicGraph,EventDrivenScheduler
ROOT=Path(os.environ['P3_ROOT']);RUN=Path(os.environ['P3_RUN']);P2=Path(os.environ['P2_ROOT'])
P0=Path(os.environ['SW_ROOT'])/'gpu_closure_1145823/case'
BACK=['metadata.json','resources.jsonl','output.log','output_timestamps.jsonl']
WORKER=ROOT/'scripts/control.py'

def atomic_json(path,value):
 tmp=path.with_suffix('.writing')
 with tmp.open('w') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
 tmp.replace(path)

def record(case,kind,**kw):
 with (case/'adapter_events.jsonl').open('a') as f:f.write(json.dumps({'time':time.time(),'kind':kind,**kw})+'\n')

def operation(case,mode,state,output=None,order=None):
 env=os.environ.copy()
 if order:env['P3_TRAINING_ORDER']=str(order)
 else:env.pop('P3_TRAINING_ORDER',None)
 record(case,'operation_start',mode=mode)
 args=[sys.executable,str(WORKER),mode,str(case/'config.json'),str(state)]
 if output:args.append(str(output))
 with (case/(mode+'.controller.log')).open('w') as log:
  subprocess.run(args,cwd=case,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
 record(case,'operation_complete',mode=mode)

def prepare(case,systems,temps,baseline=False):
 case.mkdir(parents=True);old=Path.cwd();os.chdir(case)
 try:
  j=json.loads((P0/'param.json').read_text())
  j.update(init_data_prefix=str(P2/'inputs'),init_data_sys=['data16'],init_batch_size=[2],sys_batch_size=[1,1],
    sys_configs_prefix=str(case),sys_configs=[['POSCAR0'],['POSCAR1']][:systems],fp_pp_path=str(P0/'pseudo'))
  j['user_fp_params'].update(device='cpu',nbands=128)
  j['model_devi_jobs']=[dict(sys_idx=list(range(systems)),temps=temps,nsteps=1200,trj_freq=200,ensemble='nve')]
  j['model_devi_dt']=0.00001;j['model_devi_clean_traj']=False
  j['default_training_param']['training'].update(numb_steps=2000,disp_freq=100,save_freq=2000)
  data=dpdata.System(str(P2/'inputs/data16'),fmt='deepmd/npy')
  data[0].replicate([1,1,2]).to_vasp_poscar('POSCAR0')
  if systems==2:
   strained=data[0].copy();strained.data['coords']*=1.01;strained.data['cells']*=1.01;strained.to_vasp_poscar('POSCAR1')
  m=json.loads((P0/'machine.json').read_text());m.pop('model_devi_user_backward_files',None);m.pop('fp_user_backward_files',None)
  for kind in ['train','model_devi','fp']:
   m[kind]['resources'].update(cpu_per_node=4,gpu_per_node=0 if kind=='fp' else 1,para_deg=2,group_size=1,memory_size=8)
   m[kind]['machine']['remote_root']=str(case/'dispatcher'/kind)
   if baseline:
    script=P2/'scripts'/('e3_md_step.sh' if kind=='model_devi' else 'e3_fp_step.sh')
    m[kind]['command']='bash '+str(script)
   else:
    mode='md' if kind=='model_devi' else 'fp_cpu'
    m[kind]['command']='bash '+str(P2/'scripts/task_exec.e3.sh')+' '+mode
  m['model_devi_user_backward_files']=BACK;m['fp_user_backward_files']=BACK
  (case/'config.json').write_text(json.dumps({'jdata':j,'mdata':m},indent=2))
  checkpoint=case/'iter.000000/00.train';checkpoint.mkdir(parents=True)
  for i in range(2):
   target=checkpoint/f'{i:03d}';target.mkdir();shutil.copy2(P0/f'iter.000000/00.train/{i:03d}/frozen_model.pth',target/'frozen_model.pth')
  d.post_train(0,j,d.convert_mdata(m))
  for stage in range(3):d.record_iter('record.dpgen',0,stage)
  random.seed(20261117);np.random.seed(20261117)
  assert d.make_model_devi(0,j,d.convert_mdata(m))
  if systems==2:
   for task in (case/'iter.000000/01.model_devi').glob('task.001.*'):
    source=task/'input.lammps';source.write_text(source.read_text().replace('equal 1200','equal 24000'))
    assert 'equal 24000' in source.read_text()
    job=json.loads((task/'job.json').read_text());job['nsteps']=24000;(task/'job.json').write_text(json.dumps(job,indent=2))
  d.record_iter('record.dpgen',0,3)
  with (case/'rng.initial.pkl').open('wb') as f:pickle.dump((random.getstate(),np.random.get_state()),f)
 finally:os.chdir(old)

def scientific_check(task):
 path=Path(task.cwd);mode='md' if '.md.' in task.id else 'fp'
 assert json.loads((path/'metadata.json').read_text())['exit_code']==0
 if mode=='md':
  expected=int(re.search(r'variable\s+NSTEPS\s+equal\s+(\d+)',(path/'input.lammps').read_text())[1])
  values=np.loadtxt(path/'model_devi.out');assert np.isfinite(values).all() and values[-1,0]==expected
  assert 'Loop time of' in (path/'output.log').read_text()
  assert (path/'output.log').read_text().count('to gpu 0')>=2
  for row in values:assert (path/'traj'/f'{int(row[0])}.lammpstrj').is_file()
 else:
  raw=(path/'OUT.ABACUS/running_scf.log').read_text()
  assert 'RUNNING WITH DEVICE  : CPU' in raw
  text=raw.lower()
  assert any(s in text for s in ['convergence is achieved','convergence has been achieved'])
  labels=dpdata.LabeledSystem(str(path),fmt='abacus/scf');assert len(labels)==1
  for key in ['coords','cells','energies','forces','virials']:assert np.isfinite(labels.data[key]).all()
 return True

def capture(case,stage,state):
 operation(case,'capture_'+stage,state)
 return [TaskSpec(**v) for v in json.loads((case/('capture_'+stage+'.json')).read_text())]

def run_dynamic(case,systems,select_fp,order=None):
 state={'phase':'starting','next_select':0,'completed_md':[],'cursor':0,'rng_state':str(case/'rng.after_md.pkl')}
 operation(case,'plan_md',case/'rng.initial.pkl',case/'rng.after_md.pkl')
 specs=capture(case,'md',case/'rng.initial.pkl')
 assert len(specs)==(1 if case.name=='T1' else (2 if systems==1 else 4))
 manager=DependencyManager(case/'manager.sqlite')
 graph=DynamicGraph(manager)
 for task in specs:manager.submit_task(task)
 for sid in range(systems):
  manager.seal_scope(f'iter0.md.system{sid}')
  graph.declare_future_scope(f'iter0.fp.system{sid}',[f'iter0.md.system{sid}'],'fp')
 runtime=SlurmRuntime(case/'runtime',os.environ['SLURM_JOB_ID'],os.environ['SLURMD_NODENAME'],ROOT/'scripts/step_launch.sh')
 scheduler=FIFOScheduler(manager,runtime,Resources(16,40960,2),
     lambda task:Resources(4,8192,1 if '.md.' in task.id else 0),scientific_check,case/'lifecycle.jsonl')
 event_loop=EventDrivenScheduler(scheduler,graph,fallback_seconds=.5,journal=case/'event_epochs.jsonl')
 event_loop.publish('WORKFLOW_STARTED',case.name)
 selected=[];views=[];fp_completed=set()
 try:
  while True:
   event_loop.step()
   graph.refresh()
   for seq,kind,subject in manager.events_after(state['cursor']):
    record(case,'manager_event',sequence=seq,event=kind,subject=subject)
    if kind=='scope_completed' and subject.startswith('iter0.md.system'):
     sid=int(subject.rsplit('system',1)[1]);state['completed_md'].append(sid)
    if kind=='scope_completed' and subject.startswith('iter0.fp.system'):fp_completed.add(int(subject.rsplit('system',1)[1]))
    state['cursor']=seq
   while select_fp and state['next_select'] in state['completed_md']:
    sid=state['next_select'];state['phase']='selecting';atomic_json(case/'adapter_state.json',state)
    view=case/'system_views'/f'{sid:03d}';md=view/'iter.000000/01.model_devi';md.mkdir(parents=True)
    source=case/'iter.000000/01.model_devi'
    for name in ['cur_job.json','graph.000.pth','graph.001.pth']:shutil.copy2(source/name,md/name)
    for task in source.glob(f'task.{sid:03d}.*'):shutil.copytree(task,md/task.name,symlinks=False)
    config=json.loads((case/'config.json').read_text())
    for kind in ['train','model_devi','fp']:config['mdata'][kind]['machine']['remote_root']=str(view/'dispatcher'/kind)
    (view/'config.json').write_text(json.dumps(config,indent=2))
    nextstate=case/f'rng.after_{sid}.pkl'
    operation(view,'select',Path(state['rng_state']),nextstate)
    fp_tasks=capture(view,'fp',nextstate)
    graph.expand_scope(f'iter0.fp.system{sid}',fp_tasks)
    graph.seal_scope(f'iter0.fp.system{sid}')
    event_loop.publish('DAG_UPDATED',f'iter0.fp.system{sid}')
    record(case,'fp_registered',system=sid,tasks=[t.id for t in fp_tasks])
    selected.append(sid);views.append(view);state.update(next_select=sid+1,rng_state=str(nextstate),phase='running')
   atomic_json(case/'adapter_state.json',state)
   done_md=len(set(state['completed_md']))==systems
   if done_md and (not select_fp or (len(selected)==systems and (case.name=='T2' or len(fp_completed)==systems))):
    # T2 intentionally checks only dependency/release, but any released FP tasks
    # already running are still collected; pending FP are executed as real work.
    if not scheduler.active and not manager.ready_tasks():break
   time.sleep(.5)
  if select_fp and systems==2:
   shutil.copyfile(state['rng_state'],case/'rng.after_selection.pkl')
   merged=case/'iter.000000/02.fp';merged.mkdir()
   for view in views:
    for source in (view/'iter.000000/02.fp').iterdir():
     target=merged/source.name
     if source.is_dir():shutil.copytree(source,target,symlinks=False)
     else:shutil.copyfile(source,target)
   operation(case,'plan_fp',case/'rng.after_selection.pkl',case/'rng.after_fp.pkl')
   shutil.copyfile(case/'rng.after_fp.pkl',case/'rng.final.pkl')
   state['phase']='finalizing';atomic_json(case/'adapter_state.json',state)
   operation(case,'finalize',case/'rng.final.pkl',order=order)
  state['phase']='complete';atomic_json(case/'adapter_state.json',state)
  (case/'accepted.json').write_text(json.dumps({'passed':True,'md_task_count':len(specs),'selected_systems':selected},indent=2))
 finally:
  for handle in scheduler.active.values():
   handle['process'].terminate()
  for handle in scheduler.active.values():
   try:handle['process'].wait(timeout=15)
   except subprocess.TimeoutExpired:handle['process'].kill();handle['process'].wait()
   handle['log'].close()
  event_loop.stop(); event_loop.executor.shutdown(wait=True)
  manager.db.close()


def main():
 for name,systems,temps,select in [('T1',1,[20],False),('T2',1,[20,25],True)]:
  case=RUN/name
  if (case/'accepted.json').exists():continue
  prepare(case,systems,temps);run_dynamic(case,systems,select)
 reference=RUN/'native_reference'
 if not (reference/'accepted.json').exists():
  prepare(reference,2,[20,25],baseline=True)
  state=reference/'rng.initial.pkl'
  for mode,out in [('md','rng.after_md.pkl'),('select','rng.after_selection.pkl'),('fp','rng.after_fp.pkl')]:
   target=reference/out;operation(reference,mode,state,target);state=target
  shutil.copyfile(state,reference/'rng.final.pkl');operation(reference,'finalize',reference/'rng.final.pkl')
  inputs=json.loads((reference/'iter.000001/00.train/000/input.json').read_text())
  order=[Path(s).name for s in inputs['training']['training_data']['systems'] if '/02.fp/' in s]
  atomic_json(RUN/'reference_training_order.json',order)
  (reference/'accepted.json').write_text('{"passed":true}')
 case=RUN/'T3';prepare(case,2,[20,25])
 for task in (reference/'iter.000000/01.model_devi').glob('task.*'):
  assert (task/'input.lammps').read_bytes()==(case/'iter.000000/01.model_devi'/task.name/'input.lammps').read_bytes()
 run_dynamic(case,2,True,RUN/'reference_training_order.json')

if __name__=='__main__':main()
