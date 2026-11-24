"""E3 timing/CPU profiles. Do not map container-local card0 to host card0."""
import json,sys
from pathlib import Path
from summarize_profiles import summarize
base=Path(sys.argv[1]);rows=[]
for mode in ['native_barrier','ready_system']:
 for stage in ['01.model_devi','02.fp']:
  for task in sorted((base/mode/'iter.000000'/stage).glob('task.*')):
   p=summarize(task,base/'gpu_timeseries.jsonl')
   for key in ['gpu_use_mean','gpu_use_max','gpu_memory_busy_mean','vram_peak_mib','gpu_samples']:p[key]=None
   p['gpu_attribution']='not attributed: container logical index rebases in independent DCU steps; raw host telemetry retained'
   rows.append({'mode':mode,'stage':stage,'task':task.name,**p})
execution=json.loads((base/'e3_execution.json').read_text());a,b=execution
comparisons=[]
for row in rows:
 if row['mode']!='native_barrier':continue
 co=next(x for x in rows if x['mode']=='ready_system' and x['stage']==row['stage'] and x['task']==row['task'])
 comparisons.append({'stage':row['stage'],'task':row['task'],'baseline_compute_s':row['compute_s'],'prototype_compute_s':co['compute_s'],'compute_change_percent':100*(co['compute_s']/row['compute_s']-1),'baseline_application_s':row['wall_s'],'prototype_application_s':co['wall_s']})
summary={'execution':execution,'n_pairs':1,'e2e_speedup':a['wall_s']/b['wall_s'],'e2e_reduction_percent':100*(1-b['wall_s']/a['wall_s']),'profiles':rows,'task_comparisons':comparisons,'caveat':'No full workflow timing; device placement and shared-node interference are not fully controlled.'}
(base/'e3_summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps({k:v for k,v in summary.items() if k!='profiles'},indent=2))
