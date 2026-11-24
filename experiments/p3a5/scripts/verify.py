import json,sqlite3,sys
from pathlib import Path
import numpy as np,dpdata
from summarize_profiles import summarize
r=Path(sys.argv[1]);a=r/'native_reference';b=r/'T3';checks=[]
for stage,count in [('01.model_devi',4),('02.fp',2)]:
 aa=a/'iter.000000'/stage;bb=b/'iter.000000'/stage
 assert len(list(aa.glob('task.*')))==len(list(bb.glob('task.*')))==count
 for task in sorted(aa.glob('task.*')):
  other=bb/task.name
  if stage.startswith('01'):
   assert (task/'input.lammps').read_bytes()==(other/'input.lammps').read_bytes()
   assert np.allclose(np.loadtxt(task/'model_devi.out'),np.loadtxt(other/'model_devi.out'),atol=1e-8,rtol=1e-7)
  else:
   for name in ['POSCAR','INPUT']:assert (task/name).read_bytes()==(other/name).read_bytes(),(task,name)
   x=dpdata.LabeledSystem(str(task),fmt='abacus/scf');y=dpdata.LabeledSystem(str(other),fmt='abacus/scf');assert len(x)==len(y)==1
   delta={k:float(np.max(np.abs(x.data[k]-y.data[k]))) for k in ['coords','cells','energies','forces','virials']}
   for k in delta:assert np.allclose(x.data[k],y.data[k],atol=1e-6,rtol=1e-7),(task,k,delta[k])
   checks.append({'task':task.name,'max_abs_differences':delta})
 for report in aa.glob('candidate.shuffled.*.out'):assert report.read_bytes()==(bb/report.name).read_bytes()
for name in ['rng.after_md.pkl','rng.after_selection.pkl','rng.after_fp.pkl','rng.final.pkl','record.dpgen']:
 assert (a/name).read_bytes()==(b/name).read_bytes(),name
for dataset in (a/'iter.000000/02.fp').glob('data.*'):
 x=dpdata.LabeledSystem(str(dataset),fmt='deepmd/npy');y=dpdata.LabeledSystem(str(b/'iter.000000/02.fp'/dataset.name),fmt='deepmd/npy')
 for k in ['coords','cells','energies','forces','virials']:assert np.allclose(x.data[k],y.data[k],atol=1e-6,rtol=1e-7)
for i in range(2):
 path=f'iter.000001/00.train/{i:03d}/input.json'
 assert json.loads((a/path).read_text())==json.loads((b/path).read_text()),path
 inputs=json.loads((b/path).read_text())['training']['training_data']['systems'];assert len(inputs)==3

def journal(case):return [json.loads(l) for l in (case/'lifecycle.jsonl').read_text().splitlines()]
steps=[]; host_steps=[]
for name,expected in [('T1',1),('T2',3),('T3',6)]:
 case=r/name;db=sqlite3.connect(case/'manager.sqlite')
 assert db.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]==expected
 assert db.execute('SELECT COUNT(*) FROM tasks WHERE state!="succeeded"').fetchone()[0]==0
 scope_events=db.execute('SELECT subject FROM events WHERE kind="scope_completed"').fetchall()
 assert len(scope_events)==len(set(scope_events))
 records=journal(case);finished={v['task_id']:v['time'] for v in records if v['kind']=='task_finished'}
 for file in (case/'runtime').glob('*/*/step.json'):
  v=json.loads(file.read_text());assert v['exit_code']==0
  assert len(v['affinity'])==4
  step=v['env']['SLURM_JOB_ID']+'.'+v['env']['SLURM_STEP_ID'];steps.append(step);host_steps.append(v)
  assert 'CPUs=4' in v['scontrol'] and 'mem=8G' in v['scontrol']
  if name=='T3':assert v['memory_cgroup']['effective_limit_bytes']==8589934592
 for file in (case/'runtime').glob('*/*/transfer.json'):
  v=json.loads(file.read_text());assert v['exit_code']==0 and v['outputs_validated'] and v['backward']
 if name!='T1':
  adapter=[json.loads(l) for l in (case/'adapter_events.jsonl').read_text().splitlines()]
  for view in (case/'system_views').iterdir():
   sid=int(view.name);event=next(v for v in adapter if v['kind']=='fp_registered' and v['system']==sid)
   md=[t for t in finished if '.md.' in t and f'task.{sid:03d}.' in t]
   assert len(md)==2 and all(finished[t] <= event['time'] for t in md)
   scope=f'iter0.md.system{sid}'
   scope_seq=db.execute('SELECT seq FROM events WHERE kind="scope_completed" AND subject=?',(scope,)).fetchone()[0]
   for member in md:
    member_seq=db.execute('SELECT seq FROM events WHERE kind="task_succeeded" AND subject=?',(member,)).fetchone()[0]
    assert member_seq < scope_seq
 db.close()
assert len(steps)==len(set(steps))==10
for i,x in enumerate(host_steps):
 for y in host_steps[i+1:]:
  if min(x['end'],y['end'])<=max(x['start'],y['start']):continue
  assert not(set(x['affinity'])&set(y['affinity']))
  if '.md.' in x['task_id'] and '.md.' in y['task_id']:
   assert x['env']['SLURM_STEP_GPUS'] and y['env']['SLURM_STEP_GPUS']
   assert not(set(x['env']['SLURM_STEP_GPUS'].split(','))&set(y['env']['SLURM_STEP_GPUS'].split(',')))
mdprofiles=[summarize(p,r/'gpu_timeseries.jsonl') for p in (b/'iter.000000/01.model_devi').glob('task.001.*')]
fpprofiles=[summarize(p,r/'gpu_timeseries.jsonl') for p in (b/'iter.000000/02.fp').glob('task.000.*')]
overlaps=[max(0,min(m['compute_end'],f['compute_end'])-max(m['compute_start'],f['compute_start'])) for m in mdprofiles for f in fpprofiles]
assert max(overlaps)>0,overlaps
# Require actual application affinity isolation during the proven overlap.
for md in (b/'iter.000000/01.model_devi').glob('task.001.*'):
 for fp in (b/'iter.000000/02.fp').glob('task.000.*'):
  x=json.loads((md/'metadata.json').read_text());y=json.loads((fp/'metadata.json').read_text())
  if min(x['end'],y['end'])>max(x['start'],y['start']):assert not(set(x['affinity'])&set(y['affinity']))
verdict={'passed':True,'T1':True,'T2':True,'T3':True,'unique_stageweave_job_steps':steps,
 'actual_compute_overlap_s':max(overlaps),'label_comparisons':checks,'candidate_reports_identical':True,
 'training_inputs_identical':True,'rng_states_identical':True,'record_identical':True,
 'same_system_multiple_md_gate_verified':True,'dynamic_registration_after_scope_completion':True}
(r/'P3A_VERDICT.json').write_text(json.dumps(verdict,indent=2));print(json.dumps(verdict,indent=2))
