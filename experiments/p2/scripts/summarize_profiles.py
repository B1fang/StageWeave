import json,re,statistics,sys,math
from pathlib import Path
rows=[]
def jl(p):
 if not p.exists():return []
 return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
def summarize(task,gpu_file):
 m=json.loads((task/'metadata.json').read_text());log=(task/'output.log').read_text(errors='replace');events=jl(task/'output_timestamps.jsonl');start=m['start'];end=m['end'];method='application lifetime; compute boundary unavailable'
 if m['mode'].startswith('train'):
  a=[e['time'] for e in events if 'Start to train' in e['line']];b=[e['time'] for e in events if 'average training time:' in e['line']]
  if a and b:start,end=a[0],b[-1];method='DeepMD timestamped Start to train -> average training time'
 elif m['mode']=='md':
  for e in events:
   q=re.search(r'Loop time of ([\d.e+-]+).* for (\d+) steps with (\d+) atoms',e['line'])
   if q:end=e['time'];start=end-float(q[1]);method='LAMMPS native Loop time anchored at observed output; stdout buffering uncertainty';break
 else:
  # ABACUS prints per-iteration TIME/s, which excludes input/init/cleanup.
  durations=[]
  for e in events:
   if re.match(r'^\s*(?:CG|DA|GE|RD|BPCG)\d+\s',e['line']):
    try:durations.append(float(e['line'].split()[-1]))
    except ValueError:pass
  if durations:
   end=max(e['time'] for e in events if re.match(r'^\s*(?:CG|DA|GE|RD|BPCG)\d+\s',e['line']));start=end-sum(durations);method='sum of ABACUS printed SCF iteration TIME/s; excludes initialization; output-buffer uncertainty'
 resources=[r for r in jl(task/'resources.jsonl') if start<=r['time']<=end];gpu=[];vram=[];memuse=[]
 mask=m['env'].get('ROCR_VISIBLE_DEVICES');cards=['card'+n for n in (mask or '').split(',') if n.isdigit()]
 for g in jl(gpu_file):
  if not start<=g['time']<=end:continue
  try:d=json.loads(g.get('stdout',''))
  except ValueError:continue
  for c in cards:
   x=d.get(c,{})
   try:gpu.append(float(x['HCU use (%)']));vram.append(float(x['vram Total Used Memory (MiB)']));memuse.append(float(x['HCU memory use (%)']))
   except (ValueError,KeyError):pass
 def mean(a):return statistics.mean(a) if a else None
 return dict(path=str(task),kind=m['mode'],exit_code=m['exit_code'],wall_s=m['wall_s'],compute_start=start,compute_end=end,compute_s=end-start,compute_boundary=method,cpu_cores_mean=mean([r['cpu_cores'] for r in resources]),cpu_quota_percent_mean=mean([r['cpu_cores']/len(m['affinity'])*100 for r in resources]),rss_peak_mib=max([r['rss_sum_bytes']/2**20 for r in resources],default=None),gpu_use_mean=mean(gpu),gpu_use_max=max(gpu,default=None),gpu_memory_busy_mean=mean(memuse),vram_peak_mib=max(vram,default=None),cpu_samples=len(resources),gpu_samples=len(gpu),affinity=m['affinity'],device_mask=m['env'],cgroup=m['cgroup'])
if __name__=='__main__':
 base=Path(sys.argv[1]);out=Path(sys.argv[2])
 for task in sorted(base.glob('rep_*/*')):
  if not (task/'metadata.json').exists():continue
  if 'end' not in json.loads((task/'metadata.json').read_text()):continue
  rows.append(summarize(task,base/'gpu_timeseries.jsonl'))
 out.write_text(json.dumps(rows,indent=2));print(json.dumps(rows,indent=2))
