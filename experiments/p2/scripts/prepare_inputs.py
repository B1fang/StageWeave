import itertools,json,shutil
from pathlib import Path
import numpy as np
root=Path(__file__).resolve().parents[1]; old=root.parent/'p0_platform/reports/gpu_closure_20261117/case'; out=root/'inputs';out.mkdir(exist_ok=True)
src=old/'initial';dst=out/'data16';(dst/'set.000').mkdir(parents=True,exist_ok=True)
box=np.load(src/'set.000/box.npy').reshape(-1,3,3);coords=np.load(src/'set.000/coord.npy').reshape(-1,2,3)
cs=np.concatenate([coords+np.einsum('i,fij->fj',v,box)[:,None,:] for v in itertools.product(range(2),repeat=3)],axis=1)
np.save(dst/'set.000/coord.npy',cs.reshape(len(cs),-1));np.save(dst/'set.000/box.npy',(box*2).reshape(-1,9))
for k in ['energy','virial']:np.save(dst/f'set.000/{k}.npy',np.load(src/f'set.000/{k}.npy')*8)
np.save(dst/'set.000/force.npy',np.tile(np.load(src/'set.000/force.npy'),(1,8)))
(dst/'type.raw').write_text('0\n'*16);(dst/'type_map.raw').write_text('Si\n')
p=json.loads((old/'iter.000000/00.train/000/input.json').read_text());p['model']['descriptor'].update(neuron=[16,32,64],axis_neuron=8,seed=20261117);p['model']['fitting_net'].update(neuron=[64,64,64],seed=20261118)
p['training'].update(numb_steps=2000,seed=20261119,disp_freq=100,save_freq=2000);p['training']['training_data']={'systems':['../data16'],'batch_size':[2]};p['learning_rate']['decay_steps']=200
(out/'train').mkdir(exist_ok=True);(out/'train/input.json').write_text(json.dumps(p,indent=2))
# Explicitly tiled periodic FP geometry and labels: no fabricated new labels.
cell=box[0]*np.array([2,2,4])[:,None]
fpcoords=np.concatenate([coords[0]+np.asarray(v)@box[0] for v in itertools.product(range(2),range(2),range(4))])
lines=['ATOMIC_SPECIES','Si 28.0855 pporb/Si.upf','','LATTICE_CONSTANT','1.8897261246257702','','LATTICE_VECTORS']+[' '.join(map(str,v)) for v in cell]+['','ATOMIC_POSITIONS','Cartesian','Si','0.0','32']+[' '.join(map(str,v))+' 1 1 1' for v in fpcoords]
for mode in ['cpu','gpu']:
 d=out/f'fp_{mode}';d.mkdir(exist_ok=True);(d/'STRU').write_text('\n'.join(lines)+'\n');(d/'KPT').write_text('K_POINTS\n0\nGamma\n1 1 1 0 0 0\n');shutil.copytree(old/'pseudo',d/'pporb',dirs_exist_ok=True)
 s=(old/'iter.000000/02.fp/task.000.000000/INPUT').read_text().replace('nbands 8','nbands 128').replace('device gpu',f'device {mode}')
 (d/'INPUT').write_text(s)
# Use previous two distinct models, since E1 measures the real DeepMD interface, not accuracy.
d=out/'md';d.mkdir(exist_ok=True)
for i in range(2):shutil.copyfile(old/f'iter.000000/00.train/{i:03d}/frozen_model.pth',d/f'graph.{i:03d}.pth')
shutil.copyfile(old/'iter.000000/01.model_devi/task.000.000000/conf.lmp',d/'conf.lmp')
s='''units metal
boundary p p p
atom_style atomic
read_data conf.lmp
replicate 2 2 2
mass 1 28.0855
neighbor 1.0 bin
pair_style deepmd graph.000.pth graph.001.pth out_freq 20 out_file model_devi.out
pair_coeff * * Si
velocity all create 20 26226
fix 1 all nve
timestep 0.00001
thermo_style custom step temp pe ke etotal press vol
thermo 20
run 1200
write_data final.lmp
'''
(d/'input.lammps').write_text(s)
(out/'provenance.json').write_text(json.dumps({'source':'P0/P1 real ABACUS-labelled Si2 initial two frames','construction':'exact 2x2x2 periodic tiling; extensive energy/virial multiplied by 8, forces tiled','atoms':16,'new_independent_labels':False,'MD_models':'P0/P1 two distinct frozen models; not a converged potential','purpose':'mechanism/resource measurements only'},indent=2))
