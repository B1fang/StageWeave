import os,json,time,subprocess,sys
from pathlib import Path
import torch
r={'env':{k:os.getenv(k) for k in ['HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','CUDA_VISIBLE_DEVICES']},'affinity':sorted(os.sched_getaffinity(0)),'cgroup':Path('/proc/self/cgroup').read_text(),'device_count':torch.cuda.device_count(),'torch':torch.__version__,'hip':torch.version.hip}
assert r['device_count']==1,r
x=torch.ones((32,32),dtype=torch.float64,device='cuda');y=x@x;torch.cuda.synchronize();assert bool((y==32).all());r['result']=float(y[0,0]);r['name']=torch.cuda.get_device_name(0);r['arch']=torch.cuda.get_device_properties(0).gcnArchName
r['uuid']=str(getattr(torch.cuda.get_device_properties(0),'uuid',None))
r['host_step_gpus']=sys.argv[1] if len(sys.argv)>1 else None
r['smi_identity']=subprocess.run(['/opt/hyhal/bin/hy-smi','--showuniqueid','--showbus','--json'],capture_output=True,text=True).stdout
print(json.dumps(r,indent=2))
