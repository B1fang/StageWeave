"""Minimal ready-system prototype around unchanged DP-GEN stage functions.
Scope: LAMMPS/PW ABACUS, fixed trust thresholds, complete systems in native sorted
order. Global iteration barriers remain until ALL results have been merged.
"""
import os,sys,time,json,shutil,subprocess,random,pickle
from pathlib import Path
import numpy as np,dpdata
import dpgen.generator.run as d
root=Path(os.environ['P2_ROOT']);p0=Path(os.environ['SW_ROOT'])/'gpu_closure_1145823/case';base=Path.cwd();worker=root/'scripts/e3_native_worker_v3.py';runs=[json.loads((base.parent/'005/e3_execution.json').read_text())[0]]
# Scheduling is the only mode difference; all computation inputs are generated twice with identical RNG states.
# Reuse the untouched completed native reference, not the failed v2 controller.
(base/'native_barrier').symlink_to('../005/native_barrier',target_is_directory=True)
for scheduling in ['ready_system']:
 case=base/scheduling;case.mkdir();os.chdir(case)
 j=json.loads((p0/'param.json').read_text());j.update(init_data_prefix=str(root/'inputs'),init_data_sys=['data16'],init_batch_size=[2],sys_batch_size=[1,1],sys_configs_prefix=str(case),sys_configs=[['POSCAR0'],['POSCAR1']],fp_pp_path=str(p0/'pseudo'))
 j['user_fp_params'].update(device='cpu',nbands=128)
 j['model_devi_jobs']=[dict(sys_idx=[0,1],temps=[20],nsteps=1200,trj_freq=200,ensemble='nve')]
 j['model_devi_dt']=0.00001
 j['default_training_param']['training'].update(numb_steps=2000,disp_freq=100,save_freq=2000)
 data=dpdata.System(str(root/'inputs/data16'),fmt='deepmd/npy');data[0].replicate([1,1,2]).to_vasp_poscar('POSCAR0')
 strained=data[0].copy();strained.data['coords']*=1.01;strained.data['cells']*=1.01;strained.to_vasp_poscar('POSCAR1')
 m=json.loads((p0/'machine.json').read_text());m.pop('model_devi_user_backward_files',None);m.pop('fp_user_backward_files',None)
 backward=['metadata.json','resources.jsonl','output.log','output_timestamps.jsonl']
 for kind in ['train','model_devi','fp']:
  m[kind]['resources'].update(cpu_per_node=4,gpu_per_node=0 if kind=='fp' else 1,para_deg=2,group_size=1)
  m[kind]['machine']['remote_root']=str(case/'dispatcher'/kind)
  script=root/'scripts'/('e3_md_step.sh' if kind=='model_devi' else 'e3_fp_step.sh')
  m[kind]['command']='bash '+str(script)
 m['model_devi_user_backward_files']=backward;m['fp_user_backward_files']=backward
 config={'jdata':j,'mdata':m};(case/'config.json').write_text(json.dumps(config,indent=2))
 checkpoint=case/'iter.000000/00.train';checkpoint.mkdir(parents=True)
 for i in range(2):
  target=checkpoint/f'{i:03d}';target.mkdir();shutil.copy2(p0/f'iter.000000/00.train/{i:03d}/frozen_model.pth',target/'frozen_model.pth')
 d.post_train(0,j,d.convert_mdata(m))
 for stage in range(3):d.record_iter('record.dpgen',0,stage)
 random.seed(20261117);np.random.seed(20261117)
 assert d.make_model_devi(0,j,d.convert_mdata(m))
 # A genuine larger MD task, identically specified in both modes, creates a completion skew.
 long=case/'iter.000000/01.model_devi/task.001.000000/input.lammps';long.write_text(long.read_text().replace('equal 1200','equal 24000'))
 assert 'equal 24000' in long.read_text()
 longjob=long.parent/'job.json';job=json.loads(longjob.read_text());job['nsteps']=24000;longjob.write_text(json.dumps(job,indent=2))
 d.record_iter('record.dpgen',0,3)
 state=case/'rng.initial.pkl'
 with state.open('wb') as f:pickle.dump((random.getstate(),np.random.get_state()),f)
 events=[]
 def event(kind,**kw):
  events.append(dict(time=time.time(),event=kind,**kw));(case/'events.json').write_text(json.dumps(events,indent=2))
 def launch(mode,cwd,configfile,extra=[]):
  f=(cwd/(mode+'.controller.log')).open('w');event('launch',mode=mode,cwd=str(cwd));p=subprocess.Popen([sys.executable,str(worker),mode,str(configfile)]+list(map(str,extra)),cwd=cwd,stdout=f,stderr=subprocess.STDOUT);return p,f
 def finish(p,f,mode,cwd):
  rc=p.wait();f.close();event('complete',mode=mode,cwd=str(cwd),exit_code=rc);assert rc==0,(mode,cwd,rc)
 start=time.time()
 if scheduling=='native_barrier':
  for mode,name in [('md','rng.after_md.pkl'),('select','rng.after_selection.pkl'),('fp','rng.after_fp.pkl')]:
   nextstate=case/name
   p,f=launch(mode,case,case/'config.json',[state,nextstate]);finish(p,f,mode,case);state=nextstate
  shutil.copyfile(state,case/'rng.final.pkl')
 else:
  # Stock DPDispatcher.generate_jobs seeds/shuffles the GLOBAL RNG.
  # Capture that exact full-MD submission effect before isolated per-system dispatch.
  p,f=launch('plan_md',case,case/'config.json',[state,case/'rng.after_md.pkl']);finish(p,f,'plan_md',case);state=case/'rng.after_md.pkl'
  views=[];md_procs=[]
  for i in range(2):
   view=case/'system_views'/f'{i:03d}';md=view/'iter.000000/01.model_devi';md.mkdir(parents=True)
   source=case/'iter.000000/01.model_devi'
   for common in ['cur_job.json','graph.000.pth','graph.001.pth']:shutil.copy2(source/common,md/common)
   shutil.copytree(source/f'task.{i:03d}.000000',md/f'task.{i:03d}.000000',symlinks=False)
   config2=json.loads(json.dumps(config))
   for kind in ['train','model_devi','fp']:config2['mdata'][kind]['machine']['remote_root']=str(view/'dispatcher'/kind)
   (view/'config.json').write_text(json.dumps(config2,indent=2));views.append(view)
   p,f=launch('md',view,view/'config.json',[case/'rng.initial.pkl',view/'rng.md.local.pkl']);md_procs.append((p,f))
  fp_procs=[]
  for i,view in enumerate(views):
   # Preserve native system sort order AND RNG stream. Never release a partial system.
   p,f=md_procs[i];finish(p,f,'md',view)
   event('system_ready',system=i)
   nextstate=case/f'rng.after_{i}.pkl'
   p,f=launch('select',view,view/'config.json',[state,nextstate]);finish(p,f,'select',view);state=nextstate
   p,f=launch('fp',view,view/'config.json',[state,view/'rng.fp.local.pkl']);fp_procs.append((p,f,view))
  for p,f,view in fp_procs:finish(p,f,'fp',view)
  shutil.copyfile(state,case/'rng.after_selection.pkl')
  # Dereference view-local symlinks while merging, so final parent owns a self-contained dataset.
  merged=case/'iter.000000/02.fp';merged.mkdir()
  for i,view in enumerate(views):
   for task in (view/'iter.000000/01.model_devi').glob('task.*'):
    shutil.copytree(task,case/'iter.000000/01.model_devi'/task.name,dirs_exist_ok=True,symlinks=False)
   for file in (view/'iter.000000/02.fp').iterdir():
    target=merged/file.name
    if file.is_dir():shutil.copytree(file,target,symlinks=False)
    else:shutil.copyfile(file,target)
 if scheduling=='ready_system':
  p,f=launch('plan_fp',case,case/'config.json',[case/'rng.after_selection.pkl',case/'rng.after_fp.pkl']);finish(p,f,'plan_fp',case)
  shutil.copyfile(case/'rng.after_fp.pkl',case/'rng.final.pkl')
 p,f=launch('finalize',case,case/'config.json',[case/'rng.final.pkl']);finish(p,f,'finalize',case)
 runs.append({'mode':scheduling,'start':start,'end':time.time(),'wall_s':time.time()-start});(base/'e3_execution.json').write_text(json.dumps(runs,indent=2))
 os.chdir(base)
