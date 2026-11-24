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
    contract: dict  # Native file lists/resources; not interpreted by DependencyManager.
    # Placement metadata is deliberately part of the task description rather
    # than inferred by the dependency manager.  Existing DP-GEN captures may
    # omit these fields; the multi-node scheduler then uses its request
    # callback, exactly as the single-node scheduler did.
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
    # Application Adapter provenance.  These fields are never inferred by the
    # generic scheduler from a CPU budget; ``placement_policy`` gates whether
    # the topology may be remapped at all.
    execution_mode: str = 'unknown'
    placement_policy: str = 'original_only'
    total_ranks: int = 0
    dcus_per_rank: int = 0
    # Application-provided, scheduler-visible attributes.  The core and the
    # engine never interpret them; policies and predictors may.  Documented
    # keys (all optional): ``kind`` (stage label used as an ETA model key),
    # ``work`` (abstract work units, e.g. atoms*steps), ``cpus``/``dcus``
    # (resource shape used as an ETA model key), ``priority`` (additive
    # policy bonus), ``group`` (application grouping label).
    attrs: dict = field(default_factory=dict)

def task_to_json(task):
    """Stable serialization.  Empty ``attrs`` is omitted so databases written
    before the field existed replay as identical specifications."""
    data = asdict(task)
    if not data.get('attrs'):
        data.pop('attrs', None)
    return json.dumps(data, sort_keys=True)
