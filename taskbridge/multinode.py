"""Node-aware resource accounting and Slurm Job-Step execution.

The dependency manager remains deliberately unaware of placement.  This
module owns the physical resource contract used by a scheduler and runtime:
every reservation is per node, and a multi-node task is reserved atomically
as a gang before its Job Step is launched.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time
from itertools import combinations

from .resources import Resources
from .staging import DispatcherStaging, contract_copy  # noqa: F401  (re-export)
from .execution import select_payload
from .payload import write_payload_script
from .engine import Scheduler


@dataclass(frozen=True)
class NodeCapacity:
    name: str
    capacity: Resources


@dataclass(frozen=True)
class PlacementRequest:
    """Per-node request for one Task.

    ``nodes`` is the gang size.  ``resources`` is required on every selected
    node.  A Task with ``nodes=2`` is one MPI Job Step, not two independent
    tasks.
    """

    nodes: int
    resources: Resources
    ranks_per_node: int = 1
    cpus_per_rank: int = 1
    launcher: str = 'shell'
    total_resources: Resources | None = None
    distributed: bool = False

    def __post_init__(self):
        if self.nodes < 0 or self.ranks_per_node < 1 or self.cpus_per_rank < 1:
            raise ValueError('nodes must be non-negative and ranks/cpus must be positive')
        if self.nodes == 0 and self.total_resources is None:
            raise ValueError('automatic node count requires total_resources')
        if self.total_resources is not None and not self.distributed:
            raise ValueError('total_resources requires distributed=True')


@dataclass(frozen=True)
class Placement:
    task_id: str
    nodes: tuple[str, ...]
    request: PlacementRequest
    resources_by_node: dict[str, Resources]

    def as_dict(self):
        return {'task_id': self.task_id, 'nodes': list(self.nodes),
                'request': {'nodes': self.request.nodes,
                            'resources': asdict(self.request.resources),
                            'total_resources': (asdict(self.request.total_resources)
                                                if self.request.total_resources else None),
                            'distributed': self.request.distributed,
                            'ranks_per_node': self.request.ranks_per_node,
                            'cpus_per_rank': self.request.cpus_per_rank,
                            'launcher': self.request.launcher},
                'resources_by_node': {n: asdict(r) for n, r in self.resources_by_node.items()}}


def _expand_hostlist(value: str) -> list[str]:
    """Expand the Slurm hostlist without depending on a Python Slurm module."""
    if not value:
        return []
    try:
        out = subprocess.run(['scontrol', 'show', 'hostnames', value],
                             text=True, capture_output=True, check=True).stdout
        names = [x.strip() for x in out.splitlines() if x.strip()]
        if names:
            return names
    except (OSError, subprocess.CalledProcessError):
        pass
    # Useful for deterministic offline tests and a conservative fallback when
    # the allocation launcher cannot call scontrol.
    result = []
    for token in value.split(','):
        match = re.fullmatch(r'(.*)\[(.+)\]', token)
        if not match:
            result.append(token)
            continue
        prefix, body = match.groups()
        for item in body.split(','):
            if '-' in item:
                start, end = item.split('-', 1)
                width = max(len(start), len(end))
                result.extend(prefix + str(i).zfill(width)
                              for i in range(int(start), int(end) + 1))
            else:
                result.append(prefix + item)
    return result


def _expand_count(value: str | None, count: int, default: int) -> list[int]:
    if not value:
        return [default] * count
    values = []
    for token in value.split(','):
        match = re.fullmatch(r'(\d+)(?:\(x(\d+)\))?', token.strip())
        if not match:
            raise ValueError(f'cannot parse Slurm per-node value {value!r}')
        number, repeat = int(match.group(1)), int(match.group(2) or 1)
        values.extend([number] * repeat)
    if len(values) == 1 and count > 1:
        values *= count
    if len(values) != count:
        raise ValueError(f'per-node value has {len(values)} entries for {count} nodes')
    return values


def _mem_to_mib(value: str | None) -> int:
    if not value:
        return 0
    match = re.fullmatch(r'([0-9]+)([KMGTP]?)', value.strip(), re.I)
    if not match:
        raise ValueError(f'cannot parse Slurm memory value {value!r}')
    number, unit = int(match.group(1)), match.group(2).upper()
    scale = {'': 1 / 1024 / 1024, 'K': 1 / 1024, 'M': 1,
             'G': 1024, 'T': 1024 * 1024, 'P': 1024 * 1024 * 1024}[unit]
    return int(number * scale)


def _field(text: str, name: str) -> str | None:
    match = re.search(rf'\b{name}=([^\s]+)', text)
    return match.group(1) if match else None


class AllocationResources:
    """Discover the resources of the current Slurm allocation.

    Discovery intentionally fails when a per-node value cannot be determined;
    falling back to physical node capacity would make a scientific run look
    valid while over-reserving or under-reserving the allocation.
    """

    def __init__(self, nodes: list[NodeCapacity], *, allocation_id: str,
                 source: dict):
        if not nodes:
            raise ValueError('allocation contains no nodes')
        self.nodes = tuple(nodes)
        self.allocation_id = str(allocation_id)
        self.source = source

    @classmethod
    def from_environment(cls, *, job_id: str | None = None,
                         job_text: str | None = None,
                         environ: dict | None = None,
                         hostnames: list[str] | None = None,
                         gres_name: str = 'dcu'):
        env = dict(os.environ if environ is None else environ)
        job_id = str(job_id or env.get('SLURM_JOB_ID', ''))
        if not job_id:
            raise RuntimeError('SLURM_JOB_ID is required for allocation discovery')
        if job_text is None:
            try:
                job_text = subprocess.run(['scontrol', 'show', 'job', '-dd', job_id],
                                          text=True, capture_output=True,
                                          check=True).stdout
            except (OSError, subprocess.CalledProcessError) as error:
                raise RuntimeError('cannot query Slurm allocation') from error
        hostnames = hostnames or _expand_hostlist(env.get('SLURM_JOB_NODELIST', ''))
        if not hostnames:
            raise RuntimeError('SLURM_JOB_NODELIST did not identify allocation nodes')
        n = len(hostnames)
        cpus = _expand_count(env.get('SLURM_JOB_CPUS_PER_NODE'), n,
                              int(_field(job_text, 'NumCPUs') or 0) // n)
        env_mem_value = env.get('SLURM_MEM_PER_NODE')
        mem_value = env_mem_value or _field(job_text, 'MinMemoryNode')
        # Memory values are strings with units, unlike CPU/GPU count fields.
        if mem_value:
            if env_mem_value and str(env_mem_value).isdigit():
                memories = [int(env_mem_value)] * n
            else:
                memories = [_mem_to_mib(mem_value)] * n
        else:
            memories = [0] * n
        if any(x <= 0 for x in memories):
            # Slurm may expose memory as a single job-level ReqTRES value.
            req = re.search(r'(?:AllocTRES|ReqTRES)=.*?mem=([^,\s]+)', job_text)
            memories = [_mem_to_mib(req.group(1)) if req else 0] * n
        if any(x <= 0 for x in memories):
            raise RuntimeError('per-node allocation memory is unavailable')
        gres = _field(job_text, 'TresPerNode') or ''
        dcu_match = re.search(r'(?:gres/)?' + re.escape(gres_name) + r':(?:[^:,]+:)?(\d+)', gres)
        dcu_default = int(env.get('SLURM_GPUS_ON_NODE', '0') or 0)
        if dcu_match:
            dcu_default = int(dcu_match.group(1))
        dcus = _expand_count(None, n, dcu_default)
        if any(x < 0 for x in dcus):
            raise RuntimeError('invalid per-node DCU allocation')
        if any(x <= 0 for x in cpus):
            raise RuntimeError('per-node CPU allocation is unavailable')
        nodes = [NodeCapacity(name, Resources(c, m, d))
                 for name, c, m, d in zip(hostnames, cpus, memories, dcus)]
        return cls(nodes, allocation_id=job_id,
                   source={'job_text': job_text, 'environment': {
                       k: env.get(k) for k in ('SLURM_JOB_NODELIST',
                                                'SLURM_JOB_CPUS_PER_NODE',
                                                'SLURM_MEM_PER_NODE',
                                                'SLURM_GPUS_ON_NODE')}})

    def as_dict(self):
        return {'allocation_id': self.allocation_id,
                'nodes': [{'name': n.name, 'capacity': asdict(n.capacity)}
                          for n in self.nodes], 'source': self.source}


class NodeResourceManager:
    """Atomic per-node resource ledger with gang reservation semantics."""

    def __init__(self, allocation: AllocationResources | list[NodeCapacity]):
        self.nodes = {n.name: n.capacity for n in (allocation.nodes if isinstance(allocation, AllocationResources) else allocation)}
        if not self.nodes or len(self.nodes) != len(set(self.nodes)):
            raise ValueError('node capacities must be non-empty and unique')
        self.reserved = {name: Resources(0, 0, 0) for name in self.nodes}
        self.running: dict[str, Placement] = {}

    def _free(self, name):
        cap, used = self.nodes[name], self.reserved[name]
        return Resources(cap.cpus-used.cpus, cap.memory_mib-used.memory_mib,
                         cap.dcus-used.dcus)

    def free(self, name: str | None = None):
        if name is not None:
            return self._free(name)
        return {n: self._free(n) for n in sorted(self.nodes)}

    def _fits(self, name, request):
        return request.resources.fits(self._free(name))

    @staticmethod
    def _split_total(total: Resources, combo: tuple[str, ...], hint: Resources):
        """Return deterministic, capacity-independent minimum shares.

        This helper is retained for callers that only have a topology hint.
        The placement search uses ``_allocate_total`` below so it can account
        for each node's actual free vector.
        """
        n = len(combo)
        if any(asdict(hint).values()) and total == Resources(hint.cpus * n,
                                                             hint.memory_mib * n,
                                                             hint.dcus * n):
            return {name: hint for name in combo}
        values = []
        for value in asdict(total).values():
            base, remainder = divmod(value, n)
            values.append([base + (i < remainder) for i in range(n)])
        return {name: Resources(values[0][i], values[1][i], values[2][i])
                for i, name in enumerate(combo)}

    @staticmethod
    def _allocate_total(total: Resources, combo: tuple[str, ...], free: dict[str, Resources],
                        minimum: Resources, cpus_per_rank: int = 1,
                        memory_floor_fraction: float = 0.5):
        """Find an exact non-uniform split bounded by each node's free vector.

        CPU shares are whole ranks (multiples of ``cpus_per_rank``) and every
        node of the combination receives at least one rank, so each Slurm
        component launches real ranks.  Memory is never split independently
        of CPUs: a node receives at least ``memory_floor_fraction`` of its
        CPU-proportional share (a zero ``--mem`` means *all node memory* to
        Slurm); the remainder follows free memory.  DCUs follow free DCUs.
        """
        if any(minimum_value < 0 for minimum_value in asdict(minimum).values()):
            raise ValueError('minimum per-node resources must be non-negative')
        if any(getattr(minimum, key) * len(combo) > getattr(total, key)
               for key in ('cpus', 'memory_mib', 'dcus')):
            return None
        cpr = max(1, int(cpus_per_rank))
        if total.cpus % cpr:
            return None
        shares = {name: dict(cpus=minimum.cpus, memory_mib=minimum.memory_mib, dcus=minimum.dcus)
                  for name in combo}
        # CPUs: whole ranks, greedily in combination order.
        remaining = total.cpus - minimum.cpus * len(combo)
        for name in combo:
            room = free[name].cpus - shares[name]['cpus']
            if room < 0:
                return None
            take = min(remaining, room - room % cpr)
            shares[name]['cpus'] += take
            remaining -= take
        if remaining:
            return None
        if total.cpus and any(shares[n]['cpus'] < cpr or shares[n]['cpus'] % cpr for n in combo):
            return None
        # Memory: CPU-proportional floor, then greedy remainder.
        if total.memory_mib:
            for name in combo:
                share = shares[name]['cpus'] / total.cpus if total.cpus else 1 / len(combo)
                floor = -(-int(total.memory_mib * share * memory_floor_fraction) // 1)
                shares[name]['memory_mib'] = max(shares[name]['memory_mib'], floor)
            remaining = total.memory_mib - sum(shares[n]['memory_mib'] for n in combo)
            if remaining < 0:
                return None
            for name in combo:
                room = free[name].memory_mib - shares[name]['memory_mib']
                if room < 0:
                    return None
                take = min(remaining, room)
                shares[name]['memory_mib'] += take
                remaining -= take
            if remaining:
                return None
        # DCUs: greedy within free DCUs.
        remaining = total.dcus - minimum.dcus * len(combo)
        for name in combo:
            room = free[name].dcus - shares[name]['dcus']
            if room < 0:
                return None
            take = min(remaining, room)
            shares[name]['dcus'] += take
            remaining -= take
        if remaining:
            return None
        return {name: Resources(**values) for name, values in shares.items()}

    def place(self, task_id: str, request: PlacementRequest,
              node_order: list[str] | None = None) -> Placement | None:
        if task_id in self.running:
            raise ValueError(f'task already reserved: {task_id}')
        order = [n for n in (node_order or sorted(self.nodes)) if n in self.nodes]
        if len(order) != len(self.nodes):
            raise ValueError('node_order must contain every allocation node exactly once')
        if request.total_resources is None:
            candidates = [n for n in order if self._fits(n, request)]
        else:
            # A total request may fit only after it is split across nodes.  A
            # node is a candidate when it has any free dimension; exact share
            # feasibility is checked for every combination below.
            candidates = [n for n in order if any(asdict(self._free(n)).values())]
        if request.nodes and len(candidates) < request.nodes:
            return None
        # Best-fit minimizes the residual resource vector, with node order as
        # the only deterministic tie-break.  For a gang all members receive
        # the same per-node request and are committed together.
        valid = []
        sizes = [request.nodes] if request.nodes else range(1, len(candidates) + 1)
        for size in sizes:
            for combo in combinations(candidates, size):
                if request.total_resources is None:
                    allocation = {n: request.resources for n in combo}
                else:
                    allocation = self._allocate_total(
                        request.total_resources, combo,
                        {n: self._free(n) for n in combo}, request.resources,
                        request.cpus_per_rank)
                if allocation is not None and all(allocation[n].fits(self._free(n)) for n in combo):
                    valid.append((combo, allocation))
        if not valid:
            return None

        def score(item):
            combo, allocation = item
            residual = []
            for n in combo:
                free = self._free(n); used = allocation[n]
                residual.append(Resources(free.cpus-used.cpus,
                                          free.memory_mib-used.memory_mib,
                                          free.dcus-used.dcus))
            return (len(combo), sum(x.cpus for x in residual),
                    sum(x.memory_mib for x in residual),
                    sum(x.dcus for x in residual),
                    tuple(order.index(n) for n in combo))
        selected, allocation = min(valid, key=score)
        placement = Placement(task_id, tuple(selected), request, allocation)
        for name in selected:
            old = self.reserved[name]
            need = allocation[name]
            self.reserved[name] = Resources(old.cpus + need.cpus,
                                            old.memory_mib + need.memory_mib,
                                            old.dcus + need.dcus)
        self.running[task_id] = placement
        self._assert_invariants()
        return placement

    def release(self, task_id: str):
        placement = self.running.pop(task_id)
        for name in placement.nodes:
            old = self.reserved[name]
            need = placement.resources_by_node[name]
            self.reserved[name] = Resources(old.cpus - need.cpus,
                                            old.memory_mib - need.memory_mib,
                                            old.dcus - need.dcus)
        self._assert_invariants()
        return placement

    def reserve_fixed(self, task_id: str, resources_by_node: dict[str, Resources],
                      request: PlacementRequest | None = None):
        """Atomically reserve a known node set.

        This is used when an external/runtime Task has already been placed by
        a higher-level policy.  It still performs the same fit and invariant
        checks as the search-based placer.
        """
        if task_id in self.running or not resources_by_node:
            raise ValueError('invalid or duplicate fixed reservation')
        if any(name not in self.nodes for name in resources_by_node):
            raise ValueError('fixed reservation references an unknown node')
        if any(not need.fits(self._free(name))
               for name, need in resources_by_node.items()):
            raise ValueError('fixed reservation does not fit')
        if request is None:
            first = next(iter(resources_by_node.values()))
            request = PlacementRequest(len(resources_by_node), first)
        placement = Placement(task_id, tuple(resources_by_node), request,
                              dict(resources_by_node))
        for name, need in resources_by_node.items():
            old = self.reserved[name]
            self.reserved[name] = Resources(old.cpus + need.cpus,
                                            old.memory_mib + need.memory_mib,
                                            old.dcus + need.dcus)
        self.running[task_id] = placement
        self._assert_invariants()
        return placement

    def _assert_invariants(self):
        for name, cap in self.nodes.items():
            used, free = self.reserved[name], self._free(name)
            if min(used.cpus, used.memory_mib, used.dcus) < 0:
                raise AssertionError(f'negative reservation on {name}')
            if not Resources(used.cpus, used.memory_mib, used.dcus).fits(cap):
                raise AssertionError(f'resource overcommit on {name}')
            if used.cpus + free.cpus != cap.cpus or used.memory_mib + free.memory_mib != cap.memory_mib or used.dcus + free.dcus != cap.dcus:
                raise AssertionError(f'ledger invariant violated on {name}')

    def snapshot(self):
        return {'capacity': {n: asdict(c) for n, c in sorted(self.nodes.items())},
                'reserved': {n: asdict(c) for n, c in sorted(self.reserved.items())},
                'free': {n: asdict(c) for n, c in sorted(self.free().items())},
                'running_tasks': {k: v.as_dict() for k, v in sorted(self.running.items())}}


def task_request(task, fallback) -> PlacementRequest:
    """Convert explicit TaskSpec placement fields or a fallback callback."""
    execution = (task.contract or {}).get('execution', {})
    # Old non-DP-GEN callers have no execution contract.  Preserve their
    # historical fallback semantics; only captured Tasks with explicit adapter
    # provenance receive the conservative original-only treatment.
    policy = execution.get('placement_policy') if execution else None
    if policy is None and execution:
        policy = getattr(task, 'placement_policy', 'original_only')
    if policy == 'reject':
        raise ValueError('Task command/resource contract rejected automatic admission: ' +
                         str(execution.get('reason', 'incompatible execution topology')))
    relayout_controlled = 'rank_relayout_supported' in execution
    relayout_enabled = bool(execution.get('rank_relayout_enabled', False))
    has_total = bool(task.total_cpus or task.total_memory_mib or task.total_dcus)
    if has_total and not task.distributed:
        raise ValueError('total resource requests require distributed=True')
    if (task.distributed or task.total_cpus or task.total_memory_mib or task.total_dcus or
            task.nodes != 1 or task.memory_per_node_mib or task.dcus_per_node or
            task.cpus_per_rank != 1 or task.ranks_per_node != 1 or task.launcher != 'shell'):
        per_node = Resources(task.ranks_per_node * task.cpus_per_rank,
                             task.memory_per_node_mib, task.dcus_per_node)
        total = None
        if task.distributed and (not relayout_controlled or relayout_enabled):
            total = Resources(task.total_cpus or per_node.cpus * task.nodes,
                              task.total_memory_mib or per_node.memory_mib * task.nodes,
                              task.total_dcus or per_node.dcus * task.nodes)
        minimum = Resources(0, 0, 0) if (relayout_controlled and relayout_enabled) else per_node
        nodes = 0 if task.auto_nodes else task.nodes
        runtime_launcher = ('mpi' if task.launcher in {'srun', 'mpirun', 'mpiexec', 'mpiexec.hydra'}
                            and (task.distributed or task.total_ranks > 1) else 'shell')
        return PlacementRequest(nodes, minimum, task.ranks_per_node,
                                task.cpus_per_rank, runtime_launcher, total,
                                bool(total))
    value = fallback(task)
    if isinstance(value, PlacementRequest):
        return value
    if not isinstance(value, Resources):
        raise TypeError('request callback must return Resources or PlacementRequest')
    # For an opaque/original-only payload, reserve the complete stage budget as
    # one conservative single-node step.  This is not a claim about MPI ranks;
    # it prevents the old 8-CPU reservation -> ``srun -c1`` mismatch while
    # keeping the scheduler from remapping the command across nodes.
    if policy == 'original_only':
        return PlacementRequest(1, value, ranks_per_node=1,
                                cpus_per_rank=max(1, value.cpus),
                                launcher='shell')
    return PlacementRequest(1, value)


class NodeAwareScheduler(Scheduler):
    """Compatibility name: engine + NodeLedger + FIFOPolicy (any policy may be
    passed instead via ``policy=``)."""

    def __init__(self, manager, runtime, resources, request, validate, journal,
                 policy=None, **kw):
        from .ledger import NodeLedger
        from .policy import FIFOPolicy
        super().__init__(manager, runtime, NodeLedger(resources, request),
                         policy or FIFOPolicy(), validate, journal, **kw)
        self.resources = self.ledger.nodes
        self.request = request


class MultiNodeSlurmRuntime:
    """Slurm Job-Step runtime for single-node and gang MPI tasks."""

    def __init__(self, root, job_id, launcher=None, *, staging=None, gres='dcu'):
        self.staging = staging or DispatcherStaging()
        self.gres = gres
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.job_id = str(job_id)
        self.launcher = str(Path(launcher).resolve()) if launcher else None
        if str(os.environ.get('SLURM_JOB_ID')) != self.job_id:
            raise RuntimeError('runtime must execute inside the target allocation')

    def record_initialization(self, capacity, output_path, *, strategy,
                              scheduler_name, eta_enabled, source_version):
        """Persist the real multi-node allocation before the first Task."""
        text = ''
        try:
            text = subprocess.run(['scontrol', 'show', 'job', self.job_id],
                                  text=True, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError) as error:
            text = 'scontrol_error=' + repr(error)
        def tres(prefix):
            row = next((line for line in text.splitlines()
                        if line.strip().startswith(prefix + '=')), '')
            match = re.search(r'cpu=(\d+).*?mem=([^,]+).*?gres/' + re.escape(self.gres) + r'=(\d+)', row)
            return ({'cpus': int(match.group(1)), 'memory': match.group(2),
                     'dcus': int(match.group(3))} if match else None)
        env = {key: os.environ.get(key) for key in sorted(os.environ)
               if key.startswith(('SW_', 'SLURM_', 'CUDA_VISIBLE_DEVICES',
                                  'ROCR_VISIBLE_DEVICES', 'HIP_VISIBLE_DEVICES'))}
        record = {'time': time.time(), 'allocation_id': self.job_id,
                  'slurm_requested': tres('ReqTRES'),
                  'slurm_allocated': tres('AllocTRES'),
                  'stageweave_capacity': asdict(capacity),
                  'strategy': strategy, 'scheduler_class': scheduler_name,
                  'eta_enabled': bool(eta_enabled), 'environment': env,
                  'source_version': source_version, 'scontrol_show_job': text}
        Path(output_path).write_text(json.dumps(record, indent=2, sort_keys=True))
        return record

    def launch(self, task, attempt, placement: Placement):
        request = placement.request
        directory = self.root / task.id / str(attempt)
        directory.mkdir(parents=True, exist_ok=False)
        # DPDispatcher's file contract is shared by single-node and gang
        # Tasks.  Stage once on the shared filesystem, then use that same
        # directory as the cwd for every rank in the Job Step.  A distributed
        # Task therefore sees one coherent input tree while still receiving
        # per-node Slurm resource limits.
        stage = directory / 'stage'
        stage.mkdir()
        work = stage / Path(task.cwd).name
        work.mkdir()
        contract = task.contract or {}
        staged = self.staging.prepare(task, stage, work)
        common, forward = staged['forward_common'], staged['forward']
        execution = contract.get('execution', {})
        payload = task.command
        if execution.get('status') == 'resolved':
            launcher = execution.get('launcher')
            if launcher in {'srun', 'mpirun', 'mpiexec', 'mpiexec.hydra'}:
                payload, restart_value = select_payload(execution, work)
            elif launcher == 'torchrun':
                raise ValueError('torchrun topology is parsed but Runtime remapping is not enabled')
        else:
            restart_value = None
        spec = {'task_id': task.id, 'attempt': attempt, 'command': task.command,
                'payload': payload, 'execution': execution, 'restart_value': restart_value,
                'cwd': str(work), 'native_cwd': task.cwd,
                'resources': asdict(request.resources),
                'placement': placement.as_dict(), 'started': time.time()}
        (directory / 'step_spec.json').write_text(json.dumps(spec, indent=2))
        if request.launcher not in {'shell', 'mpi'}:
            raise ValueError(f'unsupported launcher {request.launcher!r}')
        shares = placement.resources_by_node
        uniform = (len({r.cpus for r in shares.values()}) == 1 and
                   len({r.memory_mib for r in shares.values()}) == 1 and
                   len({r.dcus for r in shares.values()}) == 1)
        if not uniform and request.launcher != 'mpi':
            raise ValueError('non-uniform multi-node placement requires launcher=mpi')
        node_resources = next(iter(shares.values()))
        cmd = ['srun', '--jobid=' + self.job_id, '--exclusive', '--exact',
               '--mpi=' + ('pmix' if request.launcher == 'mpi' else 'none')]
        if uniform:
            cmd += ['--nodes=' + str(request.nodes or len(placement.nodes)),
                    '--nodelist=' + ','.join(placement.nodes),
                    '--ntasks-per-node=' + str(request.ranks_per_node),
                    '--cpus-per-task=' + str(request.cpus_per_rank),
                    '--mem=' + str(node_resources.memory_mib) + 'M',
                    '--gres=' + (self.gres + ':' + str(node_resources.dcus) if node_resources.dcus else 'none'),
                    '--cpu-bind=cores', '--chdir=' + str(work)]
        else:
            # Slurm 24 supports heterogeneous Job Steps separated by ':'.
            # Each component has its own node, rank, memory and GRES request,
            # while srun still launches one MPI_COMM_WORLD.
            if any(r.cpus % request.cpus_per_rank for r in shares.values()):
                raise ValueError('non-uniform CPU shares must be divisible by cpus_per_rank')
            for index, node in enumerate(placement.nodes):
                if index:
                    cmd.append(':')
                share = shares[node]
                ranks = share.cpus // request.cpus_per_rank
                if ranks < 1:
                    raise ValueError('non-uniform placement leaves a node without an MPI rank')
                cmd += ['--nodes=1', '--nodelist=' + node,
                        '--ntasks-per-node=' + str(ranks),
                        '--cpus-per-task=' + str(request.cpus_per_rank),
                        '--mem=' + str(share.memory_mib) + 'M',
                        '--gres=' + (self.gres + ':' + str(share.dcus) if share.dcus else 'none'),
                        '--cpu-bind=cores', '--chdir=' + str(work)]
        # `srun --jobid` creates a step from the allocation context and some
        # vendor Slurm configurations do not propagate the batch shell's
        # compiler/MPI library path unless it is explicit.  Preserve the
        # resolved runtime ABI without hard-coding cluster paths.
        library_path = os.environ.get('LD_LIBRARY_PATH')
        if library_path:
            cmd.insert(1, '--export=ALL,LD_LIBRARY_PATH=' + library_path)
            # Some vendor Slurm configurations rebuild the step environment
            # after parsing --export.  Setting the variable in the task
            # process makes the compiler/MPI ABI explicit in either case.
            cmd += ['env', 'LD_LIBRARY_PATH=' + library_path]
        # Use a non-login shell: vendor login profiles can overwrite
        # LD_LIBRARY_PATH after `env` has set the compiler/MPI ABI.
        outlog = work / task.outlog
        errlog = work / task.errlog
        outlog.parent.mkdir(parents=True, exist_ok=True)
        errlog.parent.mkdir(parents=True, exist_ok=True)
        # Keep DP-GEN's complete shell payload intact.  Appending a redirect
        # to a command string and passing it through a second ``bash -c``
        # changes precedence for composite commands (for example ``if`` and
        # ``&&``).  A script is an execution boundary, not a parser: the
        # captured payload is copied verbatim and the log redirection is
        # installed before it is evaluated.
        payload_script = write_payload_script(directory / 'payload.sh', payload,
                                              stdout=outlog, stderr=errlog)
        cmd += ['bash', str(payload_script)]
        log = (directory / 'srun.log').open('w')
        process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        manifest = {'task_id': task.id, 'attempt': attempt, 'srun': cmd,
                    'placement': placement.as_dict(), 'started': spec['started'],
                    'directory': str(directory), 'native_cwd': task.cwd,
                    'execution_cwd': str(work), 'forward_common': common,
                    'forward': forward, 'payload_script': str(payload_script),
                    'heterogeneous_step': not uniform}
        (directory / 'transfer.json').write_text(json.dumps(manifest, indent=2))
        return {'process': process, 'log': log, 'directory': directory,
                'manifest': manifest, 'task': task, 'attempt': attempt,
                'work': work}

    def collect(self, handle, validate):
        code = handle['process'].poll()
        if code is None:
            return None
        handle['log'].close()
        backward = []
        valid = False
        if code == 0:
            try:
                backward = self.staging.collect(handle['task'], handle['work'])
                valid = bool(validate(handle['task']))
            except Exception as error:
                handle['manifest']['validation_error'] = repr(error)
        manifest = dict(handle['manifest'], ended=time.time(), exit_code=code,
                        backward=backward, outputs_validated=valid)
        (handle['directory'] / 'transfer.json').write_text(json.dumps(manifest, indent=2))
        return code, valid
