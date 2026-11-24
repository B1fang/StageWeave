"""Resource vector shared by ledgers, policies and runtimes.

``dcus`` counts accelerator devices of the allocation's GRES type.  The GRES
name itself ("dcu", "gpu", ...) is a Runtime parameter, not a field here.
"""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Resources:
    cpus: int
    memory_mib: int
    dcus: int

    def fits(self, free):
        return all(0 <= a <= b for a, b in zip(asdict(self).values(), asdict(free).values()))
