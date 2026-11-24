from pathlib import Path
import itertools,shutil,numpy as np
root=Path(__file__).resolve().parents[1];out=root/'inputs'
shutil.copytree(out/'train',out/'train_cpu',dirs_exist_ok=True)
src=root.parent/'p0_platform/reports/gpu_closure_20261117/case/initial/set.000'
box=np.load(src/'box.npy').reshape(-1,3,3)[0];coords=np.load(src/'coord.npy').reshape(-1,2,3)[0]
cs=np.concatenate([coords+np.array(v)@box for v in itertools.product(range(4),repeat=3)])
lines=['ATOMIC_SPECIES','Si 28.0855 pporb/Si.upf','','LATTICE_CONSTANT','1.8897261246257702','','LATTICE_VECTORS']+[' '.join(map(str,v)) for v in box*4]+['','ATOMIC_POSITIONS','Cartesian','Si','0.0','128']+[' '.join(map(str,v))+' 1 1 1' for v in cs]
d=out/'fp_gpu128';shutil.copytree(out/'fp_gpu',d,dirs_exist_ok=True);(d/'STRU').write_text('\n'.join(lines)+'\n');(d/'INPUT').write_text((d/'INPUT').read_text().replace('nbands 128','nbands 512'))
