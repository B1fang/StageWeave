"""Run the MPI ABACUS build on the P2 Si16 label geometry with several rank
counts; compare energies/forces with each other and with the P2 serial label."""
import json, os, re, shutil, subprocess, sys
from pathlib import Path
import numpy as np

out = Path(sys.argv[1]); ranks = [int(x) for x in sys.argv[2:]]
nodes = int(os.environ.get('P6_CHECK_NODES', '1'))
tag = os.environ.get('P6_CHECK_TAG', '')  # keeps repeated runs' logs apart
wrapper = Path(os.environ.get('P6_ABACUS_WRAPPER', str(out / 'bin/abacus_mpi.sh')))
p2 = Path('/public/home/scnethpc26111/stageweave_p2/inputs')
pseudo = Path('/public/home/scnethpc26111/stageweave-p0-20261116/gpu_closure_1145823/case/pseudo/Si.upf')
data = p2 / 'data16/set.000'
box = np.load(data / 'box.npy')[0].reshape(3, 3); coord = np.load(data / 'coord.npy')[0].reshape(-1, 3)
label_e = float(np.load(data / 'energy.npy').ravel()[0])
src_input = (p2 / 'fp_cpu/INPUT').read_text()
ang2bohr = 1.8897261246257702
results = {}
for n in ranks:
    case = out / 'check' / f'np{n}_nodes{nodes}{tag}'
    shutil.rmtree(case, ignore_errors=True); case.mkdir(parents=True)
    text = re.sub(r'(?m)^device\s+\S+', 'device cpu', src_input)
    if 'device' not in text: text += 'device cpu\n'
    (case / 'INPUT').write_text(text)
    (case / 'KPT').write_text('K_POINTS\n0\nGamma\n1 1 1 0 0 0\n')
    shutil.copy(pseudo, case / 'Si.upf')
    lines = ['ATOMIC_SPECIES', 'Si 28.0855 Si.upf', '', 'LATTICE_CONSTANT', f'{ang2bohr}', '',
             'LATTICE_VECTORS'] + [' '.join(f'{x:.12f}' for x in row) for row in box] + \
            ['', 'ATOMIC_POSITIONS', 'Cartesian', '', 'Si', '0.0', str(len(coord))] + \
            [' '.join(f'{x:.12f}' for x in r) + ' 1 1 1' for r in coord]
    (case / 'STRU').write_text('\n'.join(lines) + '\n')
    text = (case / 'INPUT').read_text()
    text = re.sub(r'(?m)^pseudo_dir\s+.*$', '', text) + 'pseudo_dir ./\n'
    (case / 'INPUT').write_text(text)
    cmd = ['srun', '--exclusive', '--exact', f'--nodes={nodes}', f'--ntasks={n}', '--cpus-per-task=1',
           '--mem-per-cpu=2G', '--gres=none', '--mpi=pmix', '--cpu-bind=cores',
           'bash', str(wrapper)]
    import time; t = time.time()
    p = subprocess.run(cmd, cwd=case, stdout=(case / 'stdout.log').open('w'), stderr=subprocess.STDOUT)
    wall = time.time() - t
    log = (case / 'OUT.ABACUS/running_scf.log').read_text(errors='ignore') if (case / 'OUT.ABACUS/running_scf.log').is_file() else ''
    m = re.findall(r'!FINAL_ETOT_IS\s+(-?[\d.]+)', log)
    import dpdata
    forces = None
    try:
        ls = dpdata.LabeledSystem(str(case), fmt='abacus/scf'); forces = ls['forces'][0].tolist()
    except Exception as e:
        forces = repr(e)
    results[n] = {'exit': p.returncode, 'wall_s': wall, 'energy_ev': float(m[-1]) if m else None,
                  'forces': forces}
ok = all(r['exit'] == 0 and r['energy_ev'] is not None for r in results.values())
ref = results[ranks[0]]
summary = {'nodes': nodes, 'label_energy_ev': label_e, 'runs': {n: {k: v for k, v in r.items() if k != 'forces'} for n, r in results.items()}}
if ok:
    f0 = np.array(ref['forces'])
    summary['max_abs_dE_vs_np%d' % ranks[0]] = max(abs(r['energy_ev'] - ref['energy_ev']) for r in results.values())
    summary['max_abs_dF_vs_np%d' % ranks[0]] = max(float(np.abs(np.array(r['forces']) - f0).max()) for r in results.values())
    summary['abs_dE_vs_p2_label'] = abs(ref['energy_ev'] - label_e)
    summary['passed'] = summary['max_abs_dE_vs_np%d' % ranks[0]] < 1e-4 and summary['max_abs_dF_vs_np%d' % ranks[0]] < 1e-3
else:
    summary['passed'] = False
(out / f'check_nodes{nodes}{tag}.json').write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
sys.exit(0 if summary['passed'] else 1)
