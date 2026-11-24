"""Task description shared by every layer (pure data, no I/O)."""
from dataclasses import dataclass, asdict, field
import json


@dataclass(frozen=True)
class TaskSpec:
    id: str
    scope: str
    command: str
    cwd: str
    outlog: str
    errlog: str
    # Opaque to the state and scheduling layers.  Runtimes read only the
    # launch plan under ``contract['execution']`` (see runtime.launch) and
    # hand the rest to their staging plug-in.
    contract: dict
    # Explicit topology.  When a Task leaves these at their defaults the
    # scheduler asks its ``request`` callback for a single-node reservation.
    nodes: int = 1
    ranks_per_node: int = 1
    cpus_per_rank: int = 1
    memory_per_node_mib: int = 0
    dcus_per_node: int = 0
    launcher: str = 'shell'
    distributed: bool = False
    auto_nodes: bool = False
    total_cpus: int = 0
    total_memory_mib: int = 0
    total_dcus: int = 0
    # Set by the adapter, never inferred by the scheduler from a CPU budget.
    # ``placement_policy``: 'remap' (explicit topology may be placed),
    # 'original_only' (opaque payload: one conservative single-node step) or
    # 'reject' (``placement_reason`` says why).
    execution_mode: str = 'unknown'
    placement_policy: str = 'original_only'
    total_ranks: int = 0
    dcus_per_rank: int = 0
    # How a distributed Task's ranks may be spread over nodes:
    # 'unspecified' – total resources may be split, each node keeps at least
    #                 the per-node shape;
    # 'fixed'       – keep exactly ``nodes`` x per-node shape;
    # 'free'        – ranks may be re-laid out over any nodes (whole ranks).
    relayout: str = 'unspecified'
    placement_reason: str = ''
    # Application-provided, scheduler-visible attributes.  The core and the
    # engine never interpret them; policies and predictors may.  Documented
    # keys (all optional): ``kind`` (stage label used as an ETA model key),
    # ``work`` (abstract work units, e.g. atoms*steps), ``cpus``/``dcus``
    # (resource shape used as an ETA model key), ``priority`` (additive
    # policy bonus), ``group`` (application grouping label).
    attrs: dict = field(default_factory=dict)

# Fields added after specifications were first persisted: omitted while at
# their default, so databases written earlier replay as identical specs.
_LATER_FIELDS = {'attrs': {}, 'relayout': 'unspecified', 'placement_reason': ''}


def task_to_json(task):
    """Stable serialization (used for idempotent re-submission checks)."""
    data = asdict(task)
    for key, default in _LATER_FIELDS.items():
        if data.get(key) == default:
            data.pop(key, None)
    return json.dumps(data, sort_keys=True)
