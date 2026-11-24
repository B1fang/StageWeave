"""Derived artifacts only, from closed raw task/step/transfer evidence."""
import csv,json,sys
from pathlib import Path
from summarize_profiles import summarize
r=Path(sys.argv[1]);rows=[];operations=[]
for name in ['T1','T2','T3']:
 case=r/name
 for path in case.glob('runtime/*/*/transfer.json'):
  t=json.loads(path.read_text());host=json.loads((path.parent/'step.json').read_text())
  native=Path(t['native_cwd']);local_native=case/'iter.000000'/('01.model_devi' if '.md.' in t['task_id'] else '02.fp')/native.name
  if not local_native.exists():local_native=case/'system_views'/native.parent.parent.parent.name/'iter.000000/02.fp'/native.name
  if not local_native.exists():
   matches=list(case.glob('system_views/*/iter.000000/02.fp/'+native.name));assert len(matches)==1;local_native=matches[0]
  p=summarize(local_native,r/'gpu_timeseries.jsonl')
  rows.append({'case':name,'task_id':t['task_id'],'job_step':host['env']['SLURM_JOB_ID']+'.'+host['env']['SLURM_STEP_ID'],
   'cpu_affinity':host['affinity'],'physical_step_gpus':host['env']['SLURM_STEP_GPUS'],**t['resources'],
   'launch':t['started'],'prepared':t['prepared'],'step_start':host['start'],'step_end':host['end'],'finish':t['ended'],
   'prepare_s':t['prepared']-t['started'],'post_step_s':t['ended']-host['end'],
   'compute_start':p['compute_start'],'compute_end':p['compute_end'],'compute_s':p['compute_s'],
   'application_s':p['wall_s'],'cpu_mean_cores':p['cpu_cores_mean'],'rss_peak_mib':p['rss_peak_mib'],
   'compute_boundary':p['compute_boundary']})
 for path in case.rglob('adapter_events.jsonl'):
  starts={}
  for line in path.read_text().splitlines():
   e=json.loads(line)
   if e['kind']=='operation_start':starts[e['mode']]=e['time']
   elif e['kind']=='operation_complete':operations.append({'case':name,'directory':str(path.parent.relative_to(case)),'mode':e['mode'],'seconds':e['time']-starts[e['mode']]})
rows.sort(key=lambda t:(t['case'],t['launch']))
(r/'task_summary.json').write_text(json.dumps(rows,indent=2))
(r/'control_operation_costs.json').write_text(json.dumps(operations,indent=2))
with (r/'task_lifecycle.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
print(json.dumps({'tasks':len(rows),'preparation_total_s':sum(t['prepare_s'] for t in rows),'post_step_total_s':sum(t['post_step_s'] for t in rows),'operation_cost_total_s':sum(t['seconds'] for t in operations)},indent=2))
