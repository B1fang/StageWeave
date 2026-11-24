import json
from pathlib import Path
import numpy as np
import dpdata
records=[tuple(map(int,l.split())) for l in Path('record.dpgen').read_text().splitlines()]
assert all((0,i) in records for i in range(9)),records
assert (1,2) in records,records
train=[]
for it in ['iter.000000','iter.000001']:
 for t in sorted((Path(it)/'00.train').glob('[0-9][0-9][0-9]')):
  logs='\n'.join(p.read_text(errors='replace') for p in t.glob('*.log'))
  assert 'computing device:' in logs and 'cuda:0' in logs,str(t)
  assert (t/'frozen_model.pth').exists(),str(t)
  train.append(str(t))
assert len(train)==4,train
md=[]
for t in Path('iter.000000/01.model_devi').glob('task.*'):
 logs='\n'.join(p.read_text(errors='replace') for p in t.glob('*.log'))
 assert logs.count('to gpu 0')>=2,str(t)
 counters=json.loads((t/'hip_launches.json').read_text())
 assert sum(counters.values())>0,counters
 assert np.isfinite(np.loadtxt(t/'model_devi.out')).all()
 md.append({'task':str(t),'hip_launches':counters})
fp=[]
for t in Path('iter.000000/02.fp').glob('task.*'):
 s=(t/'OUT.ABACUS/running_scf.log').read_text()
 assert any(x in s.lower() for x in ('convergence has been achieved','convergence is achieved')),str(t)
 assert 'RUNNING WITH DEVICE  : GPU / BW' in s,str(t)
 counters=json.loads((t/'hip_launches.json').read_text())
 assert sum(counters.values())>0,counters
 assert 'device' in (t/'INPUT').read_text() and 'gpu' in (t/'INPUT').read_text()
 fp.append({'task':str(t),'hip_launches':counters})
newframes=[len(dpdata.LabeledSystem(str(t),fmt='deepmd/npy')) for t in Path('iter.000000/02.fp').glob('data.*')]
assert md and fp and sum(newframes)>0
systems=json.loads(Path('iter.000001/00.train/000/input.json').read_text())['training']['training_data']['systems']
assert any('data.iters' in s for s in systems),systems
print(json.dumps({'passed':True,'train_gpu_tasks':train,'model_devi_gpu_tasks':md,'fp_gpu_tasks':fp,'new_fp_frames':newframes,'next_training_systems':systems,'records':records},indent=2))
