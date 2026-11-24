"""Deterministic scientific RNG streams owned by an application adapter.

The core scheduler never imports this module.  An application adapter derives
streams from logical workflow identities, so submission batching and task
completion order cannot consume the stream used for scientific decisions.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import random
from typing import Any


@dataclass(frozen=True)
class ScientificRNGProvider:
    """Derive reproducible, independent Python RNG streams.

    ``master_seed`` is part of the serialized derivation key.  Logical IDs are
    deliberately explicit (for example ``(iteration, "select", system)``)
    rather than tied to the order in which asynchronous events arrive.
    """

    master_seed: int | str

    def derive_seed(self, *logical_ids: Any) -> int:
        payload = json.dumps(
            [self.master_seed, *logical_ids],
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=False,
        ).encode("utf-8")
        return int.from_bytes(hashlib.sha256(payload).digest(), "big")

    def get_rng(self, *logical_ids: Any) -> random.Random:
        return random.Random(self.derive_seed(*logical_ids))

    def get_numpy_rng(self, *logical_ids: Any):
        """Return a NumPy Generator when an adapter explicitly needs it."""
        import numpy as np

        return np.random.default_rng(self.derive_seed(*logical_ids))
