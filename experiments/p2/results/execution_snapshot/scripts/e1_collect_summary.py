import json,sys,statistics
from pathlib import Path
from summarize_profiles import summarize
run=Path(sys.argv[1]);rows=[]
for phase in ['003','003b','003c']:
 p=run/'results'/phase
 for t in sorted(p.glob('rep_*/*')):
  if not (t/'metadata.json').exists():continue
  m=json.loads((t/'metadata.json').read_text())
  if 'end' not in m:continue
  if phase=='003' and t.name=='train':continue
  if phase=='003b' and t.parent.name=='rep_1' and t.name=='train_cpu':continue
  r=summarize(t,p/'gpu_timeseries.jsonl');r['phase']=phase;rows.append(r)
agg=[]
for kind in sorted({r['kind'] for r in rows}):
 rr=[r for r in rows if r['kind']==kind];a={'kind':kind,'n':len(rr)}
 for key in ['compute_s','wall_s','cpu_cores_mean','cpu_quota_percent_mean','rss_peak_mib','gpu_use_mean','vram_peak_mib']:
  vals=[r[key] for r in rr if r[key] is not None];a[key]={'mean':statistics.mean(vals),'std':statistics.stdev(vals) if len(vals)>1 else None,'min':min(vals),'max':max(vals)} if vals else None
 agg.append(a)
(run/'e1_summary.json').write_text(json.dumps({'profiles':rows,'aggregate':agg},indent=2));print(json.dumps(agg,indent=2))
