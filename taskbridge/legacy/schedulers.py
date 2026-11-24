"""Historical scheduler class names as engine compositions.

Each class is ``scheduling.engine.Scheduler`` with a fixed ledger and policy,
so P3/P4/P5 experiment scripts keep working unchanged.  New code should build
``Scheduler(manager, runtime, ledger, make_policy(name), ...)`` directly.
"""
from ..adapters.dpgen.scheduling import JointPriority
from ..scheduling.engine import Scheduler
from ..scheduling.ledger import NodeLedger, PoolLedger
from ..scheduling.policy import FIFOPolicy, LPTPolicy, RankedPolicy


class FIFOScheduler(Scheduler):
    """Compatibility name: engine + PoolLedger + FIFOPolicy."""
    def __init__(self, manager, runtime, capacity, request, validate, journal, predictor=None, **kw):
        super().__init__(manager, runtime, PoolLedger(capacity, request),
                         FIFOPolicy(predictor=predictor), validate, journal, **kw)
        self.request = request

class LPTScheduler(Scheduler):
    """Compatibility name: engine + PoolLedger + LPTPolicy."""
    def __init__(self, manager, runtime, capacity, request, validate, journal, *, predictor, **kw):
        super().__init__(manager, runtime, PoolLedger(capacity, request),
                         LPTPolicy(predictor=predictor), validate, journal, **kw)
        self.request = request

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

class NodeAwareScheduler(Scheduler):
    """Compatibility name: engine + NodeLedger + FIFOPolicy (any policy may be
    passed instead via ``policy=``)."""

    def __init__(self, manager, runtime, resources, request, validate, journal,
                 policy=None, **kw):
        super().__init__(manager, runtime, NodeLedger(resources, request),
                         policy or FIFOPolicy(), validate, journal, **kw)
        self.resources = self.ledger.nodes
        self.request = request
