import os,time,json,subprocess,shutil,hashlib
from pathlib import Path
root=Path(os.environ['P2_ROOT']);base=Path.cwd();records=[]
(base/'shared_data.sha256.json').write_text(json.dumps({str(p.relative_to(root/'inputs/data16')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'inputs/data16').rglob('*') if p.is_file()},indent=2))
for pair in [('train','fp_cpu'),('md','fp_cpu'),('train_cpu','fp_gpu128')]:
 for rep in range(1,4):
  for scheduling in (['serial','colocate'] if rep%2 else ['colocate','serial']):
   run=base/('_'.join(pair))/f'rep_{rep}'/scheduling;run.mkdir(parents=True)
   (run/'data16').symlink_to(root/'inputs/data16')
   record={'pair':list(pair),'rep':rep,'scheduling':scheduling,'start':time.time(),'tasks':[]};procs=[]
   def launch(kind):
    d=run/kind;shutil.copytree(root/'inputs'/kind,d)
    h={str(p.relative_to(d)):hashlib.sha256(p.read_bytes()).hexdigest() for p in d.rglob('*') if p.is_file()}
    (d/'inputs.sha256.json').write_text(json.dumps(h,indent=2))
    cmd=['srun','--exclusive','--exact','--mpi=none','-N1','-n1','-c4','--mem=8G','--gres='+('none' if kind in ['fp_cpu','train_cpu'] else 'dcu:1'),'--cpu-bind=cores','bash',str(root/'scripts/gpu_container_exec.sh'),'bash',str(root/'scripts/task_exec.sh'),kind]
    f=(d/'srun.log').open('w');start=time.time();p=subprocess.Popen(cmd,cwd=d,stdout=f,stderr=subprocess.STDOUT);r={'kind':kind,'step_launch':start,'command':cmd,'path':str(d)};return p,r,f
   if scheduling=='serial':
    for kind in pair:
     p,r,f=launch(kind);r.update(exit_code=p.wait(),step_end=time.time());f.close();record['tasks'].append(r)
   else:
    procs=[launch(kind) for kind in pair]
    while procs:
     for p,r,f in list(procs):
      if p.poll() is not None:r.update(exit_code=p.returncode,step_end=time.time());f.close();record['tasks'].append(r);procs.remove((p,r,f))
     time.sleep(.1)
   record['end']=time.time();record['e2e_s']=record['end']-record['start'];records.append(record)
   (base/'e2_execution.json').write_text(json.dumps(records,indent=2))
   assert all(t['exit_code']==0 for t in record['tasks']),record
