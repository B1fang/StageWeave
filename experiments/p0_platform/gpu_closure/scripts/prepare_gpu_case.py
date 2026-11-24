import json,os,shutil
from pathlib import Path
root=Path(os.environ['SW_ROOT']);run=Path(os.environ['SW_GPU_RUN']);stage=Path(os.environ['SW_GPU_STAGE'])
case=run/'case';case.mkdir()
for name in ['initial','pseudo']:shutil.copytree(root/'minimal_case'/name,case/name,symlinks=False)
shutil.copy2(root/'minimal_case/POSCAR',case/'POSCAR')
p=json.loads((root/'minimal_case/param.json').read_text())
p.update(init_data_prefix=str(case),sys_configs_prefix=str(case),fp_pp_path=str(case/'pseudo'),train_backend='pytorch',model_format='pth',model_devi_clean_traj=False)
p['user_fp_params']['device']='gpu'
(case/'param.json').write_text(json.dumps(p,indent=2))
binroot=run/'bin';binroot.mkdir()
for name in ['train','model_devi','fp']:
 wrapper=binroot/name
 wrapper.write_text('#!/bin/bash\nset -euo pipefail\nexec srun --exclusive --exact --mpi=none -N1 -n1 -c8 --mem=20G --gres=dcu:1 --cpu-bind=cores bash "$SW_GPU_STAGE/gpu_container_exec.sh" bash "$SW_GPU_STAGE/inside_stage_exec.sh" '+name+' "$@"\n')
 wrapper.chmod(0o755)
m=json.loads((root/'minimal_case/machine.json').read_text())
m['model_devi_user_backward_files']=['hip_launches.json']
m['fp_user_backward_files']=['hip_launches.json']
for name in ['train','model_devi','fp']:
 m[name]['machine']['remote_root']=str(case/'dispatcher'/name)
 m[name]['resources'].update(cpu_per_node=8,gpu_per_node=1,group_size=1,para_deg=1)
 m[name]['command']=str(binroot/name)
(case/'machine.json').write_text(json.dumps(m,indent=2))
print(case)
