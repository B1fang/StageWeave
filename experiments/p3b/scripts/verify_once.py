import json,sqlite3,sys
from pathlib import Path
import numpy as np,dpdata
r=Path(sys.argv[1]);ref=r/'native_reference'; cases=[r/'fifo_1',r/'lpt_1']
ref_md=sorted((ref/'iter.000000/01.model_devi').glob('task.*'));ref_fp=sorted((ref/'iter.000000/02.fp').glob('task.*'))
assert len(ref_md)==32 and len(ref_fp)==8 and (ref/'accepted.json').exists()
for t in ref_md:
 v=np.loadtxt(t/'model_devi.out');assert np.isfinite(v).all() and 'Loop time of' in (t/'output.log').read_text()
for t in ref_fp:
 x=dpdata.LabeledSystem(str(t),fmt='abacus/scf');assert len(x)==1
for case in cases:
 md=sorted((case/'iter.000000/01.model_devi').glob('task.*'));fp=sorted((case/'iter.000000/02.fp').glob('task.*'));assert len(md)==32 and len(fp)==8
 for a,b in zip(ref_md,md):assert (a/'input.lammps').read_bytes()==(b/'input.lammps').read_bytes() and np.allclose(np.loadtxt(a/'model_devi.out'),np.loadtxt(b/'model_devi.out'),atol=1e-8,rtol=1e-7)
 for a,b in zip(ref_fp,fp):
  for n in ['POSCAR','INPUT']:assert (a/n).read_bytes()==(b/n).read_bytes()
  x=dpdata.LabeledSystem(str(a),fmt='abacus/scf');y=dpdata.LabeledSystem(str(b),fmt='abacus/scf')
  for k in ['coords','cells','energies','forces','virials']:assert np.allclose(x.data[k],y.data[k],atol=1e-6,rtol=1e-7)
 for n in ['rng.after_md.pkl','rng.after_selection.pkl','rng.after_fp.pkl','rng.final.pkl','record.dpgen']:assert (ref/n).read_bytes()==(case/n).read_bytes()
 for i in range(2):
  p=f'iter.000001/00.train/{i:03d}/input.json';assert json.loads((ref/p).read_text())==json.loads((case/p).read_text())
 db=sqlite3.connect(case/'manager.sqlite');assert db.execute('select count(*) from tasks').fetchone()[0]==40 and db.execute('select count(*) from tasks where state != "succeeded"').fetchone()[0]==0
 events=[json.loads(x) for x in (case/'lifecycle.jsonl').read_text().splitlines()]; starts=[e for e in events if e['kind']=='task_started'];finishes=[e for e in events if e['kind']=='task_finished']
 if not starts: starts=[q for e in events if e['kind']=='scheduling_epoch' for q in e.get('launch',[])]
 if not finishes: finishes=[q for e in events if e['kind']=='scheduling_epoch' for q in e.get('completed',[])]
 assert len(starts)==len(finishes)==40
 errors=[json.loads(x) for x in (case/'eta_errors.jsonl').read_text().splitlines()];assert len(errors)==40
 db.close()
 print(case.name,'PASS','eta_mean_abs_pct',sum(e['abs_pct_error'] for e in errors)/len(errors),'cold',sum(e['cold_start'] for e in errors))
print('P3-B reference gate and FIFO/LPT scientific equality PASS')
