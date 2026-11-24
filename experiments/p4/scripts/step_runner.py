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
 # ABACUS's validated CPU build selects its CPU backend when accelerator
 # visibility variables are absent.  Slurm already enforces --gres=none for
 # this step; exporting the sentinel value -1 makes ABACUS enter its
 # "Cannot find GPU" error path instead.
 for k in ['CUDA_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','HIP_VISIBLE_DEVICES']:
  os.environ.pop(k, None)
os.chdir(spec['cwd'])
# Execute the captured command as one complete shell payload.  Do not append
# redirects to it or wrap it in another ``bash -c``: DP-GEN Train/Restart/
# Freeze commands contain shell control operators whose grouping must remain
# exactly as generated.
payload_script=Path(spec['cwd'])/'.stageweave_payload.sh'
payload_script.write_text('#!/bin/bash\n'+spec['command']+'\n')
payload_script.chmod(0o700)
with open(spec['outlog'],'w') as out:
 if spec['outlog']==spec['errlog']:
  rc=subprocess.call(['bash',os.environ['P2_ROOT']+'/scripts/gpu_container_exec.sh','bash',str(payload_script)],stdout=out,stderr=subprocess.STDOUT)
 else:
  with open(spec['errlog'],'w') as err:rc=subprocess.call(['bash',os.environ['P2_ROOT']+'/scripts/gpu_container_exec.sh','bash',str(payload_script)],stdout=out,stderr=err)
metadata.update(end=time.time(),exit_code=rc)
Path(spec['host_metadata']).write_text(json.dumps(metadata,indent=2));sys.exit(rc)
