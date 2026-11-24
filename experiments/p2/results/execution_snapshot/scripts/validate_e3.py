import json,pickle,sys,hashlib
from pathlib import Path
import numpy as np,dpdata
from summarize_profiles import summarize
base=Path(sys.argv[1]);a=base/'native_barrier';b=base/'ready_system';comparisons=[]
for sub in ['iter.000000/01.model_devi','iter.000000/02.fp']:
 aa=a/sub;bb=b/sub
 assert len(list(aa.glob('task.*')))==2,sub
 assert sorted(x.name for x in aa.glob('task.*'))==sorted(x.name for x in bb.glob('task.*'))
 if sub.endswith('02.fp'):
  for name in [x.name for x in aa.glob('candidate.shuffled.*.out')]:assert (aa/name).read_bytes()==(bb/name).read_bytes(),name
 for t in aa.glob('task.*'):
  if sub.endswith('01.model_devi'):
   x=np.loadtxt(t/'model_devi.out');y=np.loadtxt(bb/t.name/'model_devi.out');assert np.allclose(x,y,atol=1e-8,rtol=1e-7),str(t)
   assert (t/'input.lammps').read_bytes()==(bb/t.name/'input.lammps').read_bytes()
  else:
   assert (t/'POSCAR').read_bytes()==(bb/t.name/'POSCAR').read_bytes(),str(t)
   assert (t/'INPUT').read_bytes()==(bb/t.name/'INPUT').read_bytes(),str(t)
   for directory in [t,bb/t.name]:
    log=(directory/'OUT.ABACUS/running_scf.log').read_text().lower();assert any(s in log for s in ['convergence is achieved','convergence has been achieved']),str(directory)
   x=dpdata.LabeledSystem(str(t),fmt='abacus/scf');y=dpdata.LabeledSystem(str(bb/t.name),fmt='abacus/scf');assert len(x)==len(y)==1
   deltas={}
   for k in ['coords','cells','energies','forces','virials']:
    deltas[k]=float(np.abs(x.data[k]-y.data[k]).max());assert np.allclose(x.data[k],y.data[k],atol=1e-6,rtol=1e-7),(t,k,deltas[k])
   comparisons.append({'task':t.name,'max_abs_differences':deltas})
assert len(list((a/'iter.000000/02.fp').glob('data.*')))==2
for d in (a/'iter.000000/02.fp').glob('data.*'):
 x=dpdata.LabeledSystem(str(d),fmt='deepmd/npy');y=dpdata.LabeledSystem(str(b/'iter.000000/02.fp'/d.name),fmt='deepmd/npy')
 for k in ['coords','cells','energies','forces','virials']:assert np.allclose(x.data[k],y.data[k],atol=1e-6,rtol=1e-7),(d,k)
for t in (a/'iter.000001/00.train').glob('[0-9][0-9][0-9]'):
 original=json.loads((t/'input.json').read_text());systems=original['training']['training_data']['systems'];assert len(systems)==3 and any(s.endswith('data.000') for s in systems) and any(s.endswith('data.001') for s in systems),systems
 x=(t/'input.json').read_text().replace(str(a),'<CASE>');y=(b/'iter.000001/00.train'/t.name/'input.json').read_text().replace(str(b),'<CASE>');assert json.loads(x)==json.loads(y),str(t)
assert (a/'record.dpgen').read_bytes()==(b/'record.dpgen').read_bytes()
# Exact RNG state identity is stronger than just matching the selected frame.
for state_name in ['rng.after_md.pkl','rng.after_selection.pkl','rng.after_fp.pkl','rng.final.pkl']:
 assert (a/state_name).read_bytes()==(b/state_name).read_bytes(),state_name
events=json.loads((b/'events.json').read_text());md1_end=next(e['time'] for e in events if e['event']=='complete' and e.get('mode')=='md' and e['cwd'].endswith('001'));fp0_start=next(e['time'] for e in events if e['event']=='launch' and e.get('mode')=='fp' and e['cwd'].endswith('000'))
# Actual kernel/application overlap is analyzed from returned metadata, not only this launch order.
md=json.loads((b/'system_views/001/iter.000000/01.model_devi/task.001.000000/metadata.json').read_text());fp=json.loads((b/'system_views/000/iter.000000/02.fp/task.000.000000/metadata.json').read_text());overlap=max(0,min(md['end'],fp['end'])-max(md['start'],fp['start']));assert overlap>0,overlap
md_profile=summarize(b/'system_views/001/iter.000000/01.model_devi/task.001.000000',base/'gpu_timeseries.jsonl')
fp_profile=summarize(b/'system_views/000/iter.000000/02.fp/task.000.000000',base/'gpu_timeseries.jsonl')
compute_overlap=max(0,min(md_profile['compute_end'],fp_profile['compute_end'])-max(md_profile['compute_start'],fp_profile['compute_start']))
assert compute_overlap>0,compute_overlap
assert not (set(md['affinity'])&set(fp['affinity']))
baseline_overlaps={}
for stage in ['01.model_devi','02.fp']:
 pp=[summarize(a/'iter.000000'/stage/('task.%03d.000000'%i),base/'gpu_timeseries.jsonl') for i in range(2)]
 actual=max(0,min(p['compute_end'] for p in pp)-max(p['compute_start'] for p in pp))
 assert actual>0,(stage,actual)
 baseline_overlaps[stage]=actual
v={'baseline_within_stage_compute_overlaps_s':baseline_overlaps,'compute_overlap_md1_fp0_s':compute_overlap,'disjoint_cpu':True,'passed':True,'candidate_frames_identical':True,'rng_state_identical':True,'next_training_inputs_identical':True,'iteration_record_identical':True,'data_arrays_equal_within_tolerance':True,'label_comparisons':comparisons,'application_overlap_md1_fp0_s':overlap,'fp0_launch_before_md1_worker_end_s':md1_end-fp0_start,'records':(a/'record.dpgen').read_text()}
(base/'e3_correctness.json').write_text(json.dumps(v,indent=2));print(json.dumps(v,indent=2))
