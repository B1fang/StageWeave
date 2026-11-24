"""Unprivileged per-task process-tree sampler; GPU telemetry is sampled separately."""
import os,sys,time,json,subprocess,threading,re,resource
from pathlib import Path
mode=sys.argv[1];cmd=sys.argv[2:];out=Path('.');hz=os.sysconf('SC_CLK_TCK');pg=os.sysconf('SC_PAGE_SIZE');events=[]
meta={'start':time.time(),'mode':mode,'command':cmd,'pid':os.getpid(),'affinity':sorted(os.sched_getaffinity(0)),'env':{k:os.getenv(k) for k in ['SLURM_JOB_ID','SLURM_STEP_ID','HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','CUDA_VISIBLE_DEVICES','OMP_NUM_THREADS']},'cgroup':Path('/proc/self/cgroup').read_text()}
(out/'metadata.json').write_text(json.dumps(meta,indent=2))
p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
def log():
 with open('output.log','w') as f,open('output_timestamps.jsonl','w') as t:
  for line in p.stdout:
   now=time.time();f.write(line);f.flush();t.write(json.dumps({'time':now,'line':line.rstrip()})+'\n');t.flush()
thread=threading.Thread(target=log);thread.start();previous={};last=time.time()
with open('resources.jsonl','w') as f:
 while p.poll() is None:
  now=time.time();stats={}
  for q in Path('/proc').glob('[0-9]*/stat'):
   try:
    a=q.read_text();v=a[a.rfind(')')+2:].split();stats[int(q.parent.name)]=(int(v[1]),int(v[11])+int(v[12]),int(v[21])*pg)
   except (OSError,ValueError,IndexError):pass
  ids={p.pid}
  for _ in range(8):ids.update(k for k,v in stats.items() if v[0] in ids)
  current={k:stats[k] for k in ids if k in stats};delta=sum(max(0,v[1]-previous.get(k,v)[1]) for k,v in current.items());row={'time':now,'cpu_cores':delta/hz/max(now-last,1e-6),'rss_sum_bytes':sum(v[2] for v in current.values()),'pids':sorted(current)}
  f.write(json.dumps(row)+'\n');f.flush();previous=current;last=now;time.sleep(.5)
rc=p.wait();thread.join();meta.update(end=time.time(),exit_code=rc,maxrss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss);meta['wall_s']=meta['end']-meta['start']
(out/'metadata.json').write_text(json.dumps(meta,indent=2));sys.exit(rc)
