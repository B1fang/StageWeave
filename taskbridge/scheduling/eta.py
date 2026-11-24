"""ETA prediction for scheduling policies.

The predictor is application-agnostic: it sees a Task only through a
*feature function* returning ``{'kind', 'cpus', 'dcus', 'work'}``.  The model
is a per-(kind, dcus, cpus) throughput ``seconds / work``.

The default feature function reads ``TaskSpec.attrs`` (filled by the
application Adapter).  Application-specific inference, such as the legacy
DP-GEN Task-ID/LAMMPS parsing, lives in the Adapter module
(:func:`taskbridge.dpgen_policy.dpgen_features`) and is passed explicitly.

The predictor consumes only closed historical records at construction time;
online updates are applied after a completion and never justify the same
Task's initial prediction.
"""
from dataclasses import dataclass
import json
import time
from pathlib import Path


@dataclass
class Estimate:
    seconds: float
    source: str
    samples: int
    cold_start: bool


def attrs_features(task):
    a = getattr(task, 'attrs', None) or {}
    return {'kind': str(a.get('kind', 'unknown')), 'cpus': int(a.get('cpus', 0)),
            'dcus': int(a.get('dcus', 0)), 'work': float(a.get('work', 1.0))}


def history_features(row):
    """Feature/duration from one closed history row (generic or legacy keys)."""
    kind = row.get('kind', 'unknown')
    work = row.get('work')
    if work is None:
        atoms = float(row.get('atoms', 32 if kind == 'md' else 1))
        steps = float(row.get('steps', 1200 if kind == 'md' else 1))
        work = atoms * steps
    seconds = float(row.get('seconds', row.get('compute_s', row.get('wall_s', 1))))
    return {'kind': kind, 'cpus': int(row.get('cpus', 0)), 'dcus': int(row.get('dcus', 0)),
            'work': float(work)}, seconds


class ETAPredictor:
    def __init__(self, history_path, output_path=None, features=None):
        self.history_path = Path(history_path) if history_path else None
        self.output_path = Path(output_path) if output_path else None
        self.features = features or attrs_features
        self.models = {}
        self.observations = []
        self._load_closed_history()

    @staticmethod
    def key(f):
        return (f['kind'], f['dcus'], f['cpus'])

    def _load_closed_history(self):
        if not self.history_path or not self.history_path.exists():
            return
        for row in json.loads(self.history_path.read_text()):
            f, seconds = history_features(row)
            self.models.setdefault(self.key(f), []).append(seconds / max(f['work'], 1.0))

    def _rate(self, key):
        vals = self.models.get(key, [])
        return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)

    def predict(self, task):
        f = self.features(task)
        rate, samples = self._rate(self.key(f))
        if rate is not None:
            return Estimate(max(0.1, rate * f['work']),
                            'offline+online' if samples > 1 else 'offline', samples, False)
        # Conservative cold start, clearly recorded; no current-task duration is used.
        return Estimate(max(1.0, 0.01 * f['work']), 'cold-start', 0, True)

    def observe(self, task, actual, predicted):
        f = self.features(task)
        rec = {'time': time.time(), 'task_id': task.id, 'kind': f['kind'],
               'predicted_s': predicted.seconds, 'actual_s': actual,
               'error_s': actual - predicted.seconds,
               'abs_pct_error': abs(actual - predicted.seconds) / max(actual, 1e-9),
               'source': predicted.source, 'cold_start': predicted.cold_start}
        self.observations.append(rec)
        # Online update applies only to subsequent Tasks.
        self.models.setdefault(self.key(f), []).append(actual / max(f['work'], 1.0))
        if self.output_path:
            with self.output_path.open('a') as fh:
                fh.write(json.dumps(rec) + '\n')
        return rec


class EMAPredictor(ETAPredictor):
    """ETA model whose online update uses completed Tasks only."""

    def __init__(self, history_path, output_path=None, alpha=.35, online=True, features=None):
        self.alpha = float(alpha)
        self.online = online
        super().__init__(history_path, output_path, features=features)
        self.ema = {k: sum(v) / len(v) for k, v in self.models.items()}

    def predict(self, task):
        f = self.features(task)
        key = self.key(f)
        if key in self.ema:
            return Estimate(max(.1, self.ema[key] * f['work']),
                            'ema-online' if self.observations else 'offline',
                            len(self.models.get(key, [])), False)
        return Estimate(max(1., .01 * f['work']), 'cold-start', 0, True)

    def observe(self, task, actual, predicted):
        rec = super().observe(task, actual, predicted)
        f = self.features(task)
        key = self.key(f)
        norm = actual / max(f['work'], 1.0)
        if self.online:
            self.ema[key] = norm if key not in self.ema else self.alpha * norm + (1 - self.alpha) * self.ema[key]
        rec['ema_alpha'] = self.alpha
        return rec
