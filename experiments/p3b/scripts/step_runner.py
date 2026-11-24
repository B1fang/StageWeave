import json,os,subprocess,sys,time
from pathlib import Path
spec=json.loads(Path(sys.argv[1]).read_text())
metadata={'start':time.time(),'task_id':spec['task_id'],'attempt':spec['attempt'],
          'env':{k:os.getenv(k) for k in ['SLURM_JOB_ID','SLURM_STEP_ID','SLURM_STEP_GPUS','CUDA_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','HIP_VISIBLE_DEVICES']},
          'affinity':sorted(os.sched_getaffinity(0)), 'cgroup':Path('/proc/self/cgroup').read_text()}
metadata['scontrol']=subprocess.run(['scontrol','-dd','show','step',os.environ['SLURM_JOB_ID']+'.'+os.environ['SLURM_STEP_ID']],capture_output=True,text=True).stdout
for line in metadata['cgroup'].splitlines():
 parts=line.split(':',2)
 if 'memory' in parts[1].split(','):
  base=Path('/sys/fs/cgroup/memory')/parts[2].lstrip('/')
  metadata['memory_cgroup']={}
  for name in ['memory.limit_in_bytes','memory.usage_in_bytes','memory.failcnt']:
   try:metadata['memory_cgroup'][name]=(base/name).read_text().strip()
   except OSError as e:metadata['memory_cgroup'][name]=repr(e)
  limits=[]
  for directory in [base,*base.parents]:
   if directory==Path('/sys/fs/cgroup'):break
   try:limits.append({'path':str(directory),'bytes':int((directory/'memory.limit_in_bytes').read_text())})
   except (OSError,ValueError):pass
  metadata['memory_cgroup']['ancestor_limits']=limits
  metadata['memory_cgroup']['effective_limit_bytes']=min(v['bytes'] for v in limits)
Path(spec['host_metadata']).write_text(json.dumps(metadata,indent=2))
if spec['resources']['dcus']==0:
 for k in ['CUDA_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','HIP_VISIBLE_DEVICES']:os.environ[k]='-1'
os.chdir(spec['cwd'])
with open(spec['outlog'],'w') as out:
 if spec['outlog']==spec['errlog']:
  rc=subprocess.call(['bash',os.environ['P2_ROOT']+'/scripts/gpu_container_exec.sh','bash','-c',spec.get('payload',spec['command'])],stdout=out,stderr=subprocess.STDOUT)
 else:
  with open(spec['errlog'],'w') as err:rc=subprocess.call(['bash',os.environ['P2_ROOT']+'/scripts/gpu_container_exec.sh','bash','-c',spec.get('payload',spec['command'])],stdout=out,stderr=err)
metadata.update(end=time.time(),exit_code=rc)
Path(spec['host_metadata']).write_text(json.dumps(metadata,indent=2));sys.exit(rc)
