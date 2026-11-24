import json
import os
from pathlib import Path

import numpy as np
import torch
from deepmd.infer import DeepPot

root=Path(os.environ['SW_CASE'])
model=DeepPot('frozen_model.pth',auto_batch_size=False)
parameter=next(model.deep_eval.dp.parameters())
assert parameter.device.type=='cuda', str(parameter.device)
coord=np.load(root/'initial/set.000/coord.npy')
box=np.load(root/'initial/set.000/box.npy')
types=np.loadtxt(root/'initial/type.raw',dtype=int)
energy,force,virial=model.eval(coord,box,types)
torch.cuda.synchronize()
assert all(np.isfinite(x).all() for x in (energy,force,virial))
result=dict(passed=True,device=str(parameter.device),
            torch=torch.__version__,hip=torch.version.hip,
            frames=len(coord),energy=energy.tolist(),
            force_shape=list(force.shape),allocated_bytes=torch.cuda.memory_allocated())
assert result['allocated_bytes']>0
Path('deepmd_dcu_verdict.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
