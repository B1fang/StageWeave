"""Prepare a tiny execution-validation case; labels must come from real ABACUS.

The low cutoff, short training and permissive selection thresholds are for
workflow feasibility only and do not produce a scientifically useful model.
"""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=True)
(root / 'pseudo').mkdir(exist_ok=True)
training = {
    'model': {'type_map': ['Si'], 'descriptor': {
        'type': 'se_e2_a', 'sel': [32], 'rcut_smth': 0.5, 'rcut': 3.5,
        'neuron': [4, 8], 'axis_neuron': 4, 'seed': 1},
        'fitting_net': {'neuron': [8, 8, 8], 'resnet_dt': False, 'seed': 1}},
    'learning_rate': {'type': 'exp', 'start_lr': 0.001,
                      'stop_lr': 0.00001, 'decay_steps': 10},
    'loss': {'type': 'ener', 'start_pref_e': 1, 'limit_pref_e': 1,
             'start_pref_f': 1, 'limit_pref_f': 1,
             'start_pref_v': 0, 'limit_pref_v': 0},
    'training': {'training_data': {'systems': ['initial'], 'batch_size': 1},
                 'numb_steps': 20, 'seed': 1, 'disp_file': 'lcurve.out',
                 'disp_freq': 1, 'save_freq': 10, 'save_ckpt': 'model.ckpt'},
}
fp_params = dict(calculation='scf', basis_type='pw', ntype=1, ecutwfc=30,
                 scf_thr=1e-6, scf_nmax=80, symmetry=0,
                 cal_force=1, cal_stress=1, nbands=8,
                 smearing_method='gaussian', smearing_sigma=0.01)
param = {
    'type_map': ['Si'], 'mass_map': [28.0855], 'numb_models': 2,
    'init_data_prefix': str(root), 'init_data_sys': ['initial'],
    'sys_configs_prefix': str(root), 'sys_configs': [['POSCAR']],
    'init_batch_size': [1], 'sys_batch_size': [1],
    'train_backend': 'tensorflow', 'model_format': 'pb',
    'default_training_param': training,
    'model_devi_dt': 0.0001, 'model_devi_skip': 0,
    'model_devi_f_trust_lo': 0.0, 'model_devi_f_trust_hi': 100000.0,
    'model_devi_jobs': [{'sys_idx': [0], 'temps': [50],
                         'nsteps': 10, 'trj_freq': 5, 'ensemble': 'nvt'}],
    'fp_style': 'abacus', 'fp_task_min': 1, 'fp_task_max': 1,
    'fp_accurate_threshold': 1.0, 'fp_accurate_soft_threshold': 1.0,
    'fp_pp_path': str(root / 'pseudo'), 'fp_pp_files': ['Si.upf'],
    'user_fp_params': fp_params, 'k_points': [1, 1, 1, 0, 0, 0],
    'ratio_failed': 0.0,
}
(root / 'param.json').write_text(json.dumps(param, indent=2) + '\n')
(root / 'training_template.json').write_text(json.dumps(training, indent=2) + '\n')
(root / 'fp_params.json').write_text(json.dumps(fp_params, indent=2) + '\n')
for i, shift in enumerate([0.02, -0.02]):
    p = root / f'seed_{i}'
    p.mkdir(exist_ok=True)
    poscar = ('Si2 workflow feasibility\n1.0\n'
              '0 2.715 2.715\n2.715 0 2.715\n2.715 2.715 0\n'
              'Si\n2\nCartesian\n0 0 0\n'
              f'{1.3575 + shift} 1.3575 1.3575\n')
    (p / 'POSCAR').write_text(poscar)
    if i == 0:
        (root / 'POSCAR').write_text(poscar)
print(root)
