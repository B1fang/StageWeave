"""P7 interference calibration on an exclusive node (follow-up to job 1377068).

Every run uses the production launch mechanism (``srun --exclusive --exact``,
lowest free cores), so the measured layouts are the ones the scheduler gets.

  I1  N concurrent Si96 16-rank FPs on one node, N = 2, 3, 6 (1/4/8 known)
  I2  mixed sizes: 1 Si128 + 3 Si54 (16 ranks each) concurrently
  I3  4 concurrent Si96 32-rank FPs (whole node)
  I4  FP <-> MD: one Si96 16-rank FP with 8 DCU MDs on the same node, and one
      MD alongside 7 Si96 16-rank FPs; MD and FP alone as references

Usage: fp_calib3.py OUT_DIR FP_TASK_DIR MD_TASK_DIR
"""
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path

import dpdata
import numpy as np

OUT = Path(sys.argv[1]); FP_SRC = Path(sys.argv[2]); MD_SRC = Path(sys.argv[3])
P0 = Path('/public/home/scnethpc26111/stageweave-p0-20261116/gpu_closure_1145823/case')
SHAPES = {54: (3, 3, 3), 96: (4, 4, 3), 128: (4, 4, 4)}
ANG2BOHR = 1.8897261246257702
BASE = Path(os.environ['P6_ROOT']) / 'abacus_mpi/bin/abacus_mpi.sh'
TASK_EXEC = Path(os.environ['P6_ROOT']) / 'scripts/task_exec_p6.sh'
VADER = OUT / 'abacus_vader.sh'
NODE = subprocess.run(['scontrol', 'show', 'hostnames', os.environ['SLURM_JOB_NODELIST']],
                      capture_output=True, text=True).stdout.split()[0]
ROWS = []


def record(**row):
    ROWS.append(row); print(json.dumps(row), flush=True)
    (OUT / 'interference.json').write_text(json.dumps(ROWS, indent=2))


def prepare_fp(case, atoms):
    shutil.rmtree(case, ignore_errors=True); case.mkdir(parents=True)
    text = re.sub(r'(?m)^\s*pseudo_dir\s+.*$', '', (FP_SRC / 'INPUT').read_text()) + '\npseudo_dir ./\n'
    (case / 'INPUT').write_text(text)
    shutil.copy(FP_SRC / 'KPT', case / 'KPT'); shutil.copy(P0 / 'pseudo/Si.upf', case / 'Si.upf')
    s = dpdata.System(str(P0 / 'initial'), fmt='deepmd/npy')[0].replicate(SHAPES[atoms])
    coords = s['coords'][0] + np.random.default_rng(atoms).normal(0, 0.05, s['coords'][0].shape)
    lines = ['ATOMIC_SPECIES', 'Si 28.0855 Si.upf', '', 'LATTICE_CONSTANT', f'{ANG2BOHR}', '', 'LATTICE_VECTORS'] + \
            [' '.join(f'{x:.12f}' for x in row) for row in s['cells'][0]] + \
            ['', 'ATOMIC_POSITIONS', 'Cartesian', '', 'Si', '0.0', str(len(coords))] + \
            [' '.join(f'{x:.12f}' for x in r) + ' 1 1 1' for r in coords]
    (case / 'STRU').write_text('\n'.join(lines) + '\n')


def prepare_md(case):
    shutil.rmtree(case, ignore_errors=True)
    shutil.copytree(MD_SRC, case, symlinks=False)
    for junk in ('model_devi.out', 'model_devi.log', 'log.lammps', 'traj'):
        p = case / junk
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def fp_step(case, ranks):
    cmd = ['srun', '--exclusive', '--exact', '--nodes=1', f'--nodelist={NODE}', f'--ntasks={ranks}',
           '--cpus-per-task=1', '--mem-per-cpu=3G', '--gres=none', '--mpi=pmix', '--cpu-bind=verbose,cores',
           'bash', str(VADER)]
    return subprocess.Popen(cmd, cwd=case, stdout=(case / 'stdout.log').open('w'), stderr=(case / 'srun.err').open('w'))


def md_step(case):
    cmd = ['srun', '--exclusive', '--exact', '--nodes=1', f'--nodelist={NODE}', '--ntasks=1', '--cpus-per-task=4',
           '--mem=16G', '--gres=dcu:1', '--mpi=none', '--cpu-bind=cores',
           'bash', os.environ['SW_GPU_STAGE'] + '/gpu_container_exec.sh', 'bash', str(TASK_EXEC), 'md']
    return subprocess.Popen(cmd, cwd=case, stdout=(case / 'model_devi.log').open('w'), stderr=subprocess.STDOUT)


def wait(proc, timeout=1800):
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill(); return 'timeout'


def fp_energy(case):
    log = case / 'OUT.ABACUS/running_scf.log'
    found = re.findall(r'!FINAL_ETOT_IS\s+(-?[\d.]+)', log.read_text(errors='ignore')) if log.is_file() else []
    return float(found[-1]) if found else None


def md_ok(case):
    return 'Loop time of' in (case / 'model_devi.log').read_text(errors='ignore')


def group(exp, members):
    """members: list of (kind, atoms_or_None, ranks).  Start all at once, record each."""
    started = []
    for i, (kind, atoms, ranks) in enumerate(members):
        case = OUT / f'{exp}_{i}_{kind}{atoms or ""}_np{ranks}'
        if kind == 'fp':
            prepare_fp(case, atoms); proc = fp_step(case, ranks)
        else:
            prepare_md(case); proc = md_step(case)
        started.append((i, kind, atoms, ranks, case, proc, time.time()))
    for i, kind, atoms, ranks, case, proc, t0 in started:
        rc = wait(proc)
        ok = fp_energy(case) is not None if kind == 'fp' else md_ok(case)
        record(exp=exp, member=i, kind=kind, atoms=atoms, ranks=ranks, group_size=len(members),
               group_cores=sum(r if k == 'fp' else 4 for k, _, r in members),
               exit=rc, ok=ok, wall_s=round(time.time() - t0, 2))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for g in MD_SRC.parent.glob('graph.*.pth'):          # input.lammps reads ../graph.*.pth
        shutil.copy2(g, OUT / g.name)
    text = BASE.read_text(); assert 'export OMPI_MCA_btl=self,tcp\n' in text
    VADER.write_text(text.replace('export OMPI_MCA_btl=self,tcp\n', 'export OMPI_MCA_btl=self,vader,tcp\n'))
    # References on this node (alone).
    group('ref', [('fp', 96, 16)])
    group('ref', [('fp', 128, 16)])
    group('ref', [('fp', 54, 16)])
    group('ref', [('fp', 96, 32)])
    group('ref', [('md', None, 4)])
    group('ref_md8', [('md', None, 4)] * 8)
    for n in (2, 3, 6):                                                    # I1
        group(f'I1_n{n}', [('fp', 96, 16)] * n)
    group('I2_mixed', [('fp', 128, 16)] + [('fp', 54, 16)] * 3)            # I2
    group('I3_wide', [('fp', 96, 32)] * 4)                                 # I3
    group('I4_fp_with_8md', [('fp', 96, 16)] + [('md', None, 4)] * 8)      # I4
    group('I4_md_with_7fp', [('md', None, 4)] + [('fp', 96, 16)] * 7)
    group('ref', [('fp', 96, 16)])                                         # drift check


if __name__ == '__main__':
    main()
