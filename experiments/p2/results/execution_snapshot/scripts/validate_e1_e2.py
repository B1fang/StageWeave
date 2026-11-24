import json,sys
from pathlib import Path
import numpy as np,dpdata
root=Path(sys.argv[1]);rows=[];reference={}
paths=list((root/'results/003').glob('rep_*/*'))+list((root/'results/003b').glob('rep_*/*'))+list((root/'results/003c').glob('rep_*/*'))+list((root/'results/004').glob('*/*/*/*'))
for p in sorted(paths):
 if not (p/'metadata.json').exists():continue
 if p.parent.parent.name=='003b' and p.parent.name=='rep_1' and p.name=='train_cpu':continue # oversized 20000-step pilot cancelled; retained as failure, not counted
 m=json.loads((p/'metadata.json').read_text());assert m.get('exit_code')==0,str(p)
 kind=m['mode']
 if kind=='train' and p.parent.parent.name=='003':continue # superseded tiled-label pilot, not final training input
 item={'path':str(p),'kind':kind,'correct':True}
 if kind.startswith('train'):
  a=np.loadtxt(p/'lcurve.out');assert a[-1,0]==2000 and np.isfinite(a).all(),str(p)
  assert ('computing device:      cpu' if kind=='train_cpu' else 'computing device:      cuda:0') in (p/'output.log').read_text()
  # Wall-clock columns, if present, are explicitly excluded from numeric learning-curve comparison.
  header=(p/'lcurve.out').read_text().splitlines()[0];item['header']=header;cols=[i for i,x in enumerate(header.lstrip('#').split()) if 'time' not in x.lower()]
  if cols and max(cols)<a.shape[1]:a=a[:,cols]
 elif kind=='md':
  a=np.loadtxt(p/'model_devi.out');assert np.isfinite(a).all() and a[-1,0]==1200,str(p)
  assert (p/'output.log').read_text().count('to gpu 0')>=2,str(p)
  assert (p/'final.lmp').exists();s=dpdata.System(str(p/'final.lmp'),fmt='lammps/lmp',type_map=['Si']);assert s.get_natoms()==16
 else:
  log=(p/'OUT.ABACUS/running_scf.log').read_text()
  assert any(s in log.lower() for s in ['convergence is achieved','convergence has been achieved']),str(p)
  assert ('RUNNING WITH DEVICE  : GPU / BW' in log) if 'gpu' in kind else ('RUNNING WITH DEVICE  : CPU' in log),str(p)
  s=dpdata.LabeledSystem(str(p),fmt='abacus/scf');assert len(s)==1 and s.get_natoms()==(128 if kind=='fp_gpu128' else 32),str(p)
  assert all(np.isfinite(s.data[k]).all() for k in ['energies','forces','virials'])
  item.update(energy_ev=s.data['energies'].tolist(),max_force_ev_a=float(np.abs(s.data['forces']).max()))
  a=np.r_[s.data['energies'].flatten(),s.data['forces'].flatten(),s.data['virials'].flatten()]
 if kind in reference:
  r=reference[kind];assert a.shape==r.shape,(p,a.shape,r.shape)
  tol=1e-6 if kind.startswith('fp_') else 1e-7
  diff=float(np.abs(a-r).max());item['max_abs_difference_from_first_same_kind']=diff
  assert np.allclose(a,r,atol=tol,rtol=1e-6),(p,diff)
 else:reference[kind]=a
 rows.append(item)
(root/'correctness_e1_e2.json').write_text(json.dumps({'passed':True,'tasks':rows,'tolerances':'same-kind labels absolute1e-6, train/MD absolute1e-7; relative1e-6; CPU/GPU labels separately reported'},indent=2))
print('validated',len(rows))
