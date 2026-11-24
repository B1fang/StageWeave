from pathlib import Path
import json,dpdata,numpy as np
root=Path(__file__).resolve().parents[1]
systems=[dpdata.LabeledSystem(str(root/'results/calibration_fp16'/k),fmt='abacus/scf') for k in ['fp_cpu','fp_gpu']]
assert all(len(s)==1 and s.get_natoms()==16 for s in systems)
systems[0].append(systems[1]);systems[0].to_deepmd_npy(str(root/'inputs/data16'),set_size=2)
assert np.isfinite(systems[0].data['energies']).all()
(root/'inputs/training_data_provenance.json').write_text(json.dumps({'source':'actual P2 calibration job1146607 results/001/fp_cpu and fp_gpu, converged ABACUS Si16 SCF','frames':2,'distinct_geometries':1,'independent_ensemble':False,'energies_ev':systems[0].data['energies'].tolist(),'derived_tiled_labels_used_in_final_training':False},indent=2))
print(systems[0].data['energies'])

provenance=root/'inputs/provenance.json'
d=json.loads(provenance.read_text());d.update(construction='Periodic geometry tiling; final training labels are actual P2 Si16 SCF',final_training_labels='See training_data_provenance.json',pilot_tiled_labels_used_in_final_training=False);provenance.write_text(json.dumps(d,indent=2))
