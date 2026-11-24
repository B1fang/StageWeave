"""Discover the per-node resources of the current Slurm allocation."""
from __future__ import annotations

from dataclasses import asdict
import os
import re
import subprocess

from ..model.placement import NodeCapacity
from ..model.resources import Resources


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
