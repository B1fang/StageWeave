"""Compatibility names for the P3-C rule-based schedulers.

The engine is :mod:`taskbridge.engine`; generic policies are in
:mod:`taskbridge.policy`.  ``JointScheduler``/``DAGAwareScheduler`` keep the
P3-C DP-GEN priority (:class:`taskbridge.dpgen_policy.JointPriority`) so the
archived experiments reproduce; new work should use
``Scheduler(..., policy=make_policy('joint', predictor=...))``.
"""
from .dpgen_policy import JointPriority  # noqa: F401  (legacy re-export)
from .engine import Scheduler
from .ledger import PoolLedger
from .policy import RankedPolicy, ResourcePacking  # noqa: F401  (re-export)
from .strategy import ETAPredictor, Estimate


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


class JointScheduler(Scheduler):
    """Engine + PoolLedger + legacy DP-GEN JointPriority + ResourcePacking."""

    def __init__(self, manager, runtime, capacity, request, validate, journal, *,
                 predictor, graph=None, **kw):
        super().__init__(manager, runtime, PoolLedger(capacity, request),
                         RankedPolicy(JointPriority(predictor), predictor, packing=True),
                         validate, journal, graph=graph, **kw)
        self.request = request
        self.priority = self.policy.priority


class DAGAwareScheduler(Scheduler):
    """Engine + PoolLedger + legacy JointPriority with ranked first-fit."""

    def __init__(self, manager, runtime, capacity, request, validate, journal, *,
                 predictor, graph=None, **kw):
        super().__init__(manager, runtime, PoolLedger(capacity, request),
                         RankedPolicy(JointPriority(predictor), predictor, packing=False),
                         validate, journal, graph=graph, **kw)
        self.request = request
        self.priority = self.policy.priority
