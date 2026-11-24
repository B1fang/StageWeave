import json,statistics,sys,hashlib
from pathlib import Path
from summarize_profiles import summarize
base=Path(sys.argv[1]);records=json.loads((base/'e2_execution.json').read_text());results=[]
assert len(records)==18,len(records)
expected=json.loads((base/'shared_data.sha256.json').read_text());shared=Path(__import__('os').environ['P2_ROOT'])/'inputs/data16'
assert expected=={str(p.relative_to(shared)):hashlib.sha256(p.read_bytes()).hexdigest() for p in shared.rglob('*') if p.is_file()}
for r in records:
 tasks={t['kind']:summarize(Path(t['path']),base/'gpu_timeseries.jsonl') for t in r['tasks']}
 a,b=[tasks[k] for k in r['pair']];overlap=max(0,min(a['compute_end'],b['compute_end'])-max(a['compute_start'],b['compute_start']))
 app_overlap=max(0,min(json.loads((Path(t['path'])/'metadata.json').read_text())['end'] for t in r['tasks'])-max(json.loads((Path(t['path'])/'metadata.json').read_text())['start'] for t in r['tasks']))
 cpu_seconds=0.
 for t in r['tasks']:
  previous=json.loads((Path(t['path'])/'metadata.json').read_text())['start']
  for line in (Path(t['path'])/'resources.jsonl').read_text().splitlines():
   sample=json.loads(line);cpu_seconds+=sample['cpu_cores']*max(0,sample['time']-previous);previous=sample['time']
 gpu_samples=[]
 for line in (base/'gpu_timeseries.jsonl').read_text().splitlines():
  sample=json.loads(line)
  if not r['start']<=sample['time']<=r['end']:continue
  try:
   cards=json.loads(sample['stdout']);values=[float(c['HCU use (%)']) for c in cards.values() if 'HCU use (%)' in c]
   if values:gpu_samples.append(statistics.mean(values))
  except (ValueError,KeyError):pass
 results.append({**r,'allocation_application_cpu_mean_cores':cpu_seconds/r['e2e_s'],'allocation_application_cpu_percent_of_16':100*cpu_seconds/r['e2e_s']/16,'allocation_dcu_use_mean_percent_across_two_cards':statistics.mean(gpu_samples) if gpu_samples else None,'profile':tasks,'compute_overlap_s':overlap,'application_overlap_s':app_overlap,'compute_sum_s':a['compute_s']+b['compute_s'],'compute_union_s':a['compute_s']+b['compute_s']-overlap})
comparisons=[]
for r in results:
 if r['scheduling']!='serial':continue
 c=next(x for x in results if x['pair']==r['pair'] and x['rep']==r['rep'] and x['scheduling']=='colocate')
 for k in r['pair']:
  serial_dir=Path(next(t['path'] for t in r['tasks'] if t['kind']==k));co_dir=Path(next(t['path'] for t in c['tasks'] if t['kind']==k))
  assert json.loads((serial_dir/'inputs.sha256.json').read_text())==json.loads((co_dir/'inputs.sha256.json').read_text()),(k,r['rep'])
  assert next(t['command'] for t in r['tasks'] if t['kind']==k)==next(t['command'] for t in c['tasks'] if t['kind']==k)
 assert not(set(c['profile'][r['pair'][0]]['affinity'])&set(c['profile'][r['pair'][1]]['affinity']))
 comparisons.append({'input_hashes_identical':True,'resource_commands_identical':True,'pair':r['pair'],'rep':r['rep'],'serial_e2e_s':r['e2e_s'],'colocate_e2e_s':c['e2e_s'],'e2e_speedup':r['e2e_s']/c['e2e_s'],'e2e_reduction_pct':100*(1-c['e2e_s']/r['e2e_s']),'serial_compute_union_s':r['compute_union_s'],'colocate_compute_union_s':c['compute_union_s'],'compute_overlap_s':c['compute_overlap_s'],'application_overlap_s':c['application_overlap_s'],'compute_slowdown_pct':{k:100*(c['profile'][k]['compute_s']/r['profile'][k]['compute_s']-1) for k in r['pair']},'application_slowdown_pct':{k:100*(c['profile'][k]['wall_s']/r['profile'][k]['wall_s']-1) for k in r['pair']},'disjoint_cpu':not(set(c['profile'][r['pair'][0]]['affinity'])&set(c['profile'][r['pair'][1]]['affinity']))})
summary={'runs':results,'comparisons':comparisons};(base/'e2_summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(comparisons,indent=2))
