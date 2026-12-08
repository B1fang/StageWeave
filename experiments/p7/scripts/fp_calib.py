"""Calibrate the P7 FP cost model on Sugon: ABACUS PW SCF (the DP-GEN FP INPUT
of P6) for Si supercells, 8/16 ranks on one node and split evenly over two
nodes (ob1/TCP), to measure size scaling, rank scaling and the cross-node
penalty.  Structures are rattled (0.05 Å, fixed seed) to resemble MD frames.

Usage: fp_calib.py OUT_DIR FP_TASK_DIR [atoms ...]
"""
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path

import dpdata
import numpy as np

OUT = Path(sys.argv[1]); SRC = Path(sys.argv[2])
ATOMS = [int(a) for a in sys.argv[3:]] or [16, 32, 54, 64, 96, 128]
SHAPES = {16: (2, 2, 2), 32: (2, 2, 4), 54: (3, 3, 3), 64: (4, 4, 2), 96: (4, 4, 3), 128: (4, 4, 4)}
P0 = Path('/public/home/scnethpc26111/stageweave-p0-20261116/gpu_closure_1145823/case')
ABACUS = Path(os.environ['P6_ROOT']) / 'abacus_mpi/bin/abacus_mpi.sh'
CONFIGS = [(8, 1), (16, 1), (8, 2), (16, 2)]       # (ranks, nodes); nodes=2 splits evenly
ANG2BOHR = 1.8897261246257702


def structure(atoms):
    base = dpdata.System(str(P0 / 'initial'), fmt='deepmd/npy')[0]
    s = base.replicate(SHAPES[atoms])
    rng = np.random.default_rng(atoms)
    coords = s['coords'][0] + rng.normal(0, 0.05, s['coords'][0].shape)
    return s['cells'][0], coords


def prepare(case, atoms):
    shutil.rmtree(case, ignore_errors=True); case.mkdir(parents=True)
    text = (SRC / 'INPUT').read_text()
    text = re.sub(r'(?m)^\s*pseudo_dir\s+.*$', '', text) + '\npseudo_dir ./\n'
    (case / 'INPUT').write_text(text)
    shutil.copy(SRC / 'KPT', case / 'KPT')
    shutil.copy(P0 / 'pseudo/Si.upf', case / 'Si.upf')
    cell, coords = structure(atoms)
    lines = ['ATOMIC_SPECIES', 'Si 28.0855 Si.upf', '', 'LATTICE_CONSTANT', f'{ANG2BOHR}', '',
             'LATTICE_VECTORS'] + [' '.join(f'{x:.12f}' for x in row) for row in cell] + \
            ['', 'ATOMIC_POSITIONS', 'Cartesian', '', 'Si', '0.0', str(len(coords))] + \
            [' '.join(f'{x:.12f}' for x in r) + ' 1 1 1' for r in coords]
    (case / 'STRU').write_text('\n'.join(lines) + '\n')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for atoms in ATOMS:
        for ranks, nodes in CONFIGS:
            case = OUT / f'si{atoms}_np{ranks}_N{nodes}'
            prepare(case, atoms)
            cmd = ['srun', '--exclusive', '--exact', f'--nodes={nodes}', f'--ntasks={ranks}',
                   f'--ntasks-per-node={ranks // nodes}', '--cpus-per-task=1', '--mem-per-cpu=2G',
                   '--gres=none', '--mpi=pmix', '--cpu-bind=cores', 'bash', str(ABACUS)]
            t = time.time()
            try:
                p = subprocess.run(cmd, cwd=case, stdout=(case / 'stdout.log').open('w'),
                                   stderr=subprocess.STDOUT, timeout=1200)
                rc = p.returncode
            except subprocess.TimeoutExpired:
                rc = 'timeout'
            wall = time.time() - t
            log = case / 'OUT.ABACUS/running_scf.log'
            text = log.read_text(errors='ignore') if log.is_file() else ''
            energy = re.findall(r'!FINAL_ETOT_IS\s+(-?[\d.]+)', text)
            scf = len(re.findall(r'(?m)^\s*(?:CG|DA|DAV)\d+', text)) or text.count('ELEC=')
            row = {'atoms': atoms, 'ranks': ranks, 'nodes': nodes, 'exit': rc, 'wall_s': round(wall, 2),
                   'energy_ev': float(energy[-1]) if energy else None, 'scf_steps': scf}
            rows.append(row); print(json.dumps(row), flush=True)
            (OUT / 'fp_calibration.json').write_text(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
