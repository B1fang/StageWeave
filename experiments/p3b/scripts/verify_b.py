import json,sqlite3,sys
from pathlib import Path
import numpy as np, dpdata
r=Path(sys.argv[1]); ref=r/'native_reference'; cases=[r/f'{s.lower()}_{i}' for s in ['FIFO','LPT'] for i in range(1,4)]
assert (ref/'accepted.json').exists()
ref_md=sorted((ref/'iter.000000/01.model_devi').glob('task.*')); ref_fp=sorted((ref/'iter.000000/02.fp').glob('task.*'))
assert len(ref_md)==32 and len(ref_fp)==8
assert (ref/'record.dpgen').exists()
for t in ref_md:
 vals=np.loadtxt(t/'model_devi.out'); assert np.isfinite(vals).all() and 'Loop time of' in (t/'output.log').read_text()
for t in ref_fp:
 raw=(t/'OUT.ABACUS/running_scf.log').read_text(); assert 'RUNNING WITH DEVICE  : CPU' in raw
 x=dpdata.LabeledSystem(str(t),fmt='abacus/scf'); assert len(x)==1
 for k in ['coords','cells','energies','forces','virials']: assert np.isfinite(x.data[k]).all()
for i in range(2): assert (ref/f'iter.000001/00.train/{i:03d}/input.json').exists()
for case in cases:
 md=sorted((case/'iter.000000/01.model_devi').glob('task.*')); fp=sorted((case/'iter.000000/02.fp').glob('task.*'))
 assert len(md)==len(ref_md)==32 and len(fp)==len(ref_fp)==8
 for a,b in zip(ref_md,md):
  assert (a/'input.lammps').read_bytes()==(b/'input.lammps').read_bytes()
  assert np.allclose(np.loadtxt(a/'model_devi.out'),np.loadtxt(b/'model_devi.out'),atol=1e-8,rtol=1e-7)
 for a,b in zip(ref_fp,fp):
  for n in ['POSCAR','INPUT']: assert (a/n).read_bytes()==(b/n).read_bytes()
  x=dpdata.LabeledSystem(str(a),fmt='abacus/scf');y=dpdata.LabeledSystem(str(b),fmt='abacus/scf')
  for k in ['coords','cells','energies','forces','virials']: assert np.allclose(x.data[k],y.data[k],atol=1e-6,rtol=1e-7)
 for n in ['rng.after_md.pkl','rng.after_selection.pkl','rng.after_fp.pkl','rng.final.pkl','record.dpgen']:
  assert (ref/n).read_bytes()==(case/n).read_bytes(),(case,n)
 for i in range(2):
  p=f'iter.000001/00.train/{i:03d}/input.json';assert json.loads((ref/p).read_text())==json.loads((case/p).read_text())
 db=sqlite3.connect(case/'manager.sqlite')
 assert db.execute('select count(*) from tasks').fetchone()[0]==40
 assert db.execute('select count(*) from tasks where state != "succeeded"').fetchone()[0]==0
 db.close()
 events=[json.loads(x) for x in (case/'lifecycle.jsonl').read_text().splitlines()]
 starts=[e for e in events if e['kind']=='task_started'];finishes=[e for e in events if e['kind']=='task_finished']
 assert len(starts)==len(finishes)==40
 eta=[e for e in starts if 'predicted_s' in e]; assert len(eta)==40
 errors=[json.loads(x) for x in (case/'eta_errors.jsonl').read_text().splitlines()];assert len(errors)==40
 assert all('cold_start' in e and 'abs_pct_error' in e for e in errors)
 # Every system's FP registration follows all four members.
 ad=[json.loads(x) for x in (case/'adapter_events.jsonl').read_text().splitlines()]
 done={e['task_id']:e['time'] for e in finishes}
 for e in [x for x in ad if x['kind']=='fp_registered']:
  sid=e['system']; members=[k for k in done if f'.md.task.{sid:03d}.' in k];assert len(members)==4
  assert max(done[k] for k in members)<=e['time']
print(json.dumps({'passed':True,'reference_md_tasks':32,'reference_fp_tasks':8,'runs':6,'tasks_per_run':40},indent=2))
