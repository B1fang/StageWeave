"""P7 FP cost-model calibration on *exclusive* nodes (the design target:
StageWeave owns whole nodes).  Job 1376807 ran on shared nodes and was
contaminated by other tenants (Si54 8 ranks: 76.8 s on a busy node vs 45.4 s
on a quiet one), so it is not used for the model.

Experiments (ABACUS PW SCF with the P6 DP-GEN FP INPUT, rattled Si supercells):
  A  size x rank scaling on one node           atoms x {8,16,32} ranks
  B  even split over two nodes                 compare with A
  C  self-interference: N identical FPs run concurrently on one node
  D  NUMA placement inside a node: block vs cyclic rank distribution
  E  intra-node byte layer: TCP-only vs vader (shared memory)

Usage: fp_calib2.py OUT_DIR FP_TASK_DIR
"""
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path

import dpdata
import numpy as np

OUT = Path(sys.argv[1]); SRC = Path(sys.argv[2])
P0 = Path('/public/home/scnethpc26111/stageweave-p0-20261116/gpu_closure_1145823/case')
SHAPES = {16: (2, 2, 2), 32: (2, 2, 4), 54: (3, 3, 3), 64: (4, 4, 2), 96: (4, 4, 3), 128: (4, 4, 4)}
ANG2BOHR = 1.8897261246257702
BASE = Path(os.environ['P6_ROOT']) / 'abacus_mpi/bin/abacus_mpi.sh'
WRAP = {'tcp': OUT / 'abacus_tcp.sh', 'vader': OUT / 'abacus_vader.sh'}


def wrappers():
    text = BASE.read_text()
    WRAP['tcp'].write_text(text)
    assert 'export OMPI_MCA_btl=self,tcp\n' in text
    WRAP['vader'].write_text(text.replace('export OMPI_MCA_btl=self,tcp\n', 'export OMPI_MCA_btl=self,vader,tcp\n'))


def prepare(case, atoms):
    shutil.rmtree(case, ignore_errors=True); case.mkdir(parents=True)
    text = re.sub(r'(?m)^\s*pseudo_dir\s+.*$', '', (SRC / 'INPUT').read_text()) + '\npseudo_dir ./\n'
    (case / 'INPUT').write_text(text)
    shutil.copy(SRC / 'KPT', case / 'KPT'); shutil.copy(P0 / 'pseudo/Si.upf', case / 'Si.upf')
    s = dpdata.System(str(P0 / 'initial'), fmt='deepmd/npy')[0].replicate(SHAPES[atoms])
    coords = s['coords'][0] + np.random.default_rng(atoms).normal(0, 0.05, s['coords'][0].shape)
    lines = ['ATOMIC_SPECIES', 'Si 28.0855 Si.upf', '', 'LATTICE_CONSTANT', f'{ANG2BOHR}', '', 'LATTICE_VECTORS'] + \
            [' '.join(f'{x:.12f}' for x in row) for row in s['cells'][0]] + \
            ['', 'ATOMIC_POSITIONS', 'Cartesian', '', 'Si', '0.0', str(len(coords))] + \
            [' '.join(f'{x:.12f}' for x in r) + ' 1 1 1' for r in coords]
    (case / 'STRU').write_text('\n'.join(lines) + '\n')


def launch(case, ranks, nodes, wrapper='vader', dist=None, node=None):
    cmd = ['srun', '--exclusive', '--exact', f'--nodes={nodes}', f'--ntasks={ranks}',
           f'--ntasks-per-node={ranks // nodes}', '--cpus-per-task=1', '--mem-per-cpu=3G',
           '--gres=none', '--mpi=pmix', '--cpu-bind=verbose,cores']
    if dist: cmd.append(f'--distribution={dist}')
    if node: cmd.append(f'--nodelist={node}')
    cmd += ['bash', str(WRAP[wrapper])]
    return subprocess.Popen(cmd, cwd=case, stdout=(case / 'stdout.log').open('w'), stderr=(case / 'srun.err').open('w'))


def result(case, proc, t0, timeout=1800):
    try:
        rc = proc.wait(timeout=max(1, timeout - (time.time() - t0)))
    except subprocess.TimeoutExpired:
        proc.kill(); rc = 'timeout'
    log = case / 'OUT.ABACUS/running_scf.log'
    text = log.read_text(errors='ignore') if log.is_file() else ''
    energy = re.findall(r'!FINAL_ETOT_IS\s+(-?[\d.]+)', text)
    return rc, float(energy[-1]) if energy else None


ROWS = []


def record(**row):
    ROWS.append(row); print(json.dumps(row), flush=True)
    (OUT / 'fp_calibration2.json').write_text(json.dumps(ROWS, indent=2))


def single(exp, atoms, ranks, nodes=1, wrapper='vader', dist=None, rep=1):
    case = OUT / f'{exp}_si{atoms}_np{ranks}_N{nodes}_{wrapper}_{dist or "block"}_r{rep}'
    prepare(case, atoms); t0 = time.time()
    rc, e = result(case, launch(case, ranks, nodes, wrapper, dist), t0)
    record(exp=exp, atoms=atoms, ranks=ranks, nodes=nodes, btl=wrapper, dist=dist or 'block', rep=rep,
           concurrent=1, exit=rc, wall_s=round(time.time() - t0, 2), energy_ev=e)


def concurrent(exp, atoms, ranks, copies, node):
    cases = []
    for i in range(copies):
        case = OUT / f'{exp}_si{atoms}_np{ranks}_x{copies}_{i}'
        prepare(case, atoms); cases.append(case)
    t0 = time.time()
    procs = [(c, launch(c, ranks, 1, 'vader', None, node), time.time()) for c in cases]
    walls = []
    for c, p, start in procs:
        rc, e = result(c, p, start)
        walls.append(round(time.time() - start, 2))
        record(exp=exp, atoms=atoms, ranks=ranks, nodes=1, btl='vader', dist='block', rep=1,
               concurrent=copies, copy=len(walls) - 1, exit=rc, wall_s=walls[-1], energy_ev=e)


def main():
    OUT.mkdir(parents=True, exist_ok=True); wrappers()
    node0 = subprocess.run(['scontrol', 'show', 'hostnames', os.environ['SLURM_JOB_NODELIST']],
                           capture_output=True, text=True).stdout.split()[0]
    for atoms in (32, 54, 64, 96, 128):                       # A
        for ranks in (8, 16, 32):
            single('A', atoms, ranks)
    for atoms in (54, 96):                                    # B
        for ranks in (16, 32):
            single('B', atoms, ranks, nodes=2)
    single('A', 96, 16, rep=2)                                # repeatability on an exclusive node
    for copies in (4, 8):                                     # C: 4x16 and 8x16 ranks on one node
        concurrent('C', 96, 16, copies, node0)
    for ranks in (16, 32):                                    # D: spread ranks over NUMA domains
        single('D', 96, ranks, dist='block:cyclic')
    single('E', 96, 16, wrapper='tcp')                        # E: TCP-only intra-node
    single('E', 96, 16, nodes=2, wrapper='tcp')


if __name__ == '__main__':
    main()
