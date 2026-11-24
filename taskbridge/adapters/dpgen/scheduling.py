"""DP-GEN-specific scheduling knowledge (Adapter side).

Everything here understands DP-GEN Task naming, LAMMPS/ABACUS inputs or the
Train/MD/FP pipeline.  Generic modules (engine, policy, ledger, strategy)
never import this module; an Adapter passes these objects in explicitly.

* :func:`dpgen_task_attrs` – fills ``TaskSpec.attrs`` at capture time.
* :func:`dpgen_features` – legacy ETA feature inference from Task IDs and
  task-directory files, for Tasks captured before ``attrs`` existed.
* :class:`JointPriority` – the P3-C/P4 DP-GEN priority rule, kept verbatim
  for reproducing those experiments (use with ``policy.RankedPolicy``).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ...scheduling.eta import attrs_features


# --------------------------------------------------------------------------
# Capture-time attributes
# --------------------------------------------------------------------------

def _poscar_atoms(path):
    lines = Path(path).read_text().splitlines()
    for index in (5, 6):
        fields = lines[index].split()
        if fields and all(x.isdigit() for x in fields):
            return sum(int(x) for x in fields)
    raise ValueError('cannot read atom counts from ' + str(path))


def _lammps_atoms(path):
    for line in Path(path).read_text().splitlines()[:20]:
        m = re.match(r'\s*(\d+)\s+atoms\s*$', line)
        if m:
            return int(m.group(1))
    raise ValueError('no atom count in ' + str(path))


def _stru_atoms(path):
    lines = [x.split('#')[0].split('//')[0].strip() for x in Path(path).read_text().splitlines()]
    total, i = 0, lines.index('ATOMIC_POSITIONS') + 2
    while i < len(lines):
        if not lines[i]:
            i += 1
            continue
        # element, magnetism, count, then `count` coordinate lines
        count = int(lines[i + 2].split()[0])
        total += count
        i += 3 + count
    return total


def task_atoms(task_dir):
    d = Path(task_dir)
    for name, reader in (('POSCAR', _poscar_atoms), ('conf.lmp', _lammps_atoms), ('STRU', _stru_atoms)):
        if (d / name).is_file():
            try:
                return reader(d / name)
            except (ValueError, IndexError):
                continue
    return None


def _lammps_steps(task_dir):
    p = Path(task_dir) / 'input.lammps'
    if p.is_file():
        m = re.search(r'variable\s+NSTEPS\s+equal\s+(\d+)', p.read_text(errors='ignore'))
        if m:
            return int(m.group(1))
    return None


def _train_steps(task_dir):
    p = Path(task_dir) / 'input.json'
    if p.is_file():
        try:
            return int(json.loads(p.read_text())['training']['numb_steps'])
        except (KeyError, ValueError, TypeError):
            return None
    return None


def dpgen_task_attrs(stage, task_dir, resources, system=None):
    """Scheduler-visible attributes of one captured DP-GEN Task.

    ``work`` approximates relative cost within one ``kind``: MD atoms*steps,
    FP atoms**3 (plane-wave SCF scaling), Train numb_steps.  Absolute time is
    learned by the ETA model per (kind, dcus, cpus).
    """
    resources = resources or {}
    attrs = {'kind': stage,
             'cpus': int(resources.get('cpu_per_node', resources.get('cpus', 0)) or 0),
             'dcus': int(resources.get('gpu_per_node', resources.get('dcus', 0)) or 0)}
    if system is not None:
        attrs['group'] = f'system{int(system)}'
    atoms = task_atoms(task_dir)
    if atoms:
        attrs['atoms'] = atoms
    if stage == 'md':
        steps = _lammps_steps(task_dir)
        if steps:
            attrs['steps'] = steps
        if atoms and steps:
            attrs['work'] = float(atoms * steps)
    elif stage == 'fp':
        if atoms:
            attrs['work'] = float(atoms) ** 3
    elif stage == 'train':
        steps = _train_steps(task_dir)
        if steps:
            attrs['steps'] = steps
            attrs['work'] = float(steps)
    return attrs


# --------------------------------------------------------------------------
# Legacy feature inference (pre-attrs captures, P3-B/P3-C/P4 reproduction)
# --------------------------------------------------------------------------

def dpgen_features(task):
    attrs = getattr(task, 'attrs', None) or {}
    if 'kind' in attrs and 'work' in attrs:
        return attrs_features(task)
    kind = attrs.get('kind', 'md' if '.md.' in task.id else 'fp')
    res = (task.contract or {}).get('resources', {}) if hasattr(task, 'contract') else {}
    cpus = int(res.get('cpu_per_node', res.get('cpus', 4)))
    dcus = int(res.get('gpu_per_node', res.get('dcus', 1 if kind == 'md' else 0)))
    if kind == 'md':
        steps = _lammps_steps(task.cwd) or 1200
        # The LAMMPS input carries no atom count; keep the historical default.
        atoms = 32
    else:
        steps, atoms = 1, 1
    return {'kind': kind, 'cpus': cpus, 'dcus': dcus, 'work': float(atoms * steps)}


def dpgen_history_features(row):
    """Legacy history rows (P3-A/P3-B task summaries) carry ``atoms``/``steps``
    instead of ``work``; MD defaults to the historical 32 atoms x 1200 steps."""
    kind = row.get('kind', 'unknown')
    work = row.get('work')
    if work is None:
        atoms = float(row.get('atoms', 32 if kind == 'md' else 1))
        steps = float(row.get('steps', 1200 if kind == 'md' else 1))
        work = atoms * steps
    seconds = float(row.get('seconds', row.get('compute_s', row.get('wall_s', 1))))
    return {'kind': kind, 'cpus': int(row.get('cpus', 0)), 'dcus': int(row.get('dcus', 0)),
            'work': float(work)}, seconds


# --------------------------------------------------------------------------
# Legacy P3-C Joint priority
# --------------------------------------------------------------------------

class JointPriority:
    """DP-GEN Joint rule: FP is a completed scientific barrier; the final MD of
    a system gets extra weight so the system does not become a straggler."""

    def __init__(self, predictor):
        self.predictor = predictor

    def _system(self, task):
        m = re.search(r'\.md\.task\.(\d+)\.', task.id)
        return m.group(1) if m else None

    def rank(self, ready, all_tasks):
        rows = []
        for task in ready:
            est = self.predictor.predict(task)
            sid = self._system(task)
            md = [t for t in all_tasks if sid and f'.md.task.{sid}.' in t['id'] and t['state'] != 'succeeded']
            remaining = len(md)
            kind = 'fp' if '.fp.' in task.id else 'md'
            barrier = 20.0 if kind == 'fp' else (12.0 if remaining <= 1 else 3.0)
            tail = 8.0 / max(est.seconds, 1.)
            score = barrier + tail + (5.0 if kind == 'fp' else 0.0)
            reason = {'kind': kind, 'system': sid, 'remaining_md': remaining, 'barrier': barrier, 'tail_term': tail}
            rows.append({'task': task, 'estimate': est, 'score': score, 'reason': reason})
        return sorted(rows, key=lambda x: (-x['score'], -x['estimate'].seconds, x['task'].id))
