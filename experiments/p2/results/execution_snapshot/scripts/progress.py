import json,sys
from pathlib import Path
from summarize_profiles import summarize
base=Path(sys.argv[1]);records=json.loads((base/'e2_execution.json').read_text())
print('completed runs',len(records),'of 18')
for r in records:
 if r['scheduling']!='serial':continue
 cc=[c for c in records if c['pair']==r['pair'] and c['rep']==r['rep'] and c['scheduling']=='colocate']
 if not cc:continue
 c=cc[0]
 try:p=[summarize(Path(t['path']),base/'gpu_timeseries.jsonl') for t in c['tasks']]
 except json.JSONDecodeError:
  print('Live telemetry append not complete; defer this progress-only read.');continue
 overlap=max(0,min(t['compute_end'] for t in p)-max(t['compute_start'] for t in p))
 print(r['pair'],r['rep'],'serial',round(r['e2e_s'],2),'co',round(c['e2e_s'],2),'speedup',round(r['e2e_s']/c['e2e_s'],3),'compute_overlap',round(overlap,2))
