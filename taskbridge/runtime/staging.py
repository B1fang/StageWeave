"""File staging interface for Runtimes and generic copy helpers.

A staging object moves a Task's inputs into its isolated execution directory
before the Step and its outputs back afterwards.  Runtimes call only
``prepare(task, stage, work) -> {'forward_common': [...], 'forward': [...]}``
and ``collect(task, work) -> [published paths]``.  The file-contract format
belongs to an application adapter (for DPDispatcher, see
``taskbridge.adapters.dpdispatcher.DispatcherStaging``).
"""
from __future__ import annotations

import glob
import shutil
from pathlib import Path


def copy_item(source, target):
    source, target = Path(source), Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True, symlinks=False)
    else:
        shutil.copy2(source, target, follow_symlinks=True)


def contract_copy(source, target, patterns):
    """Strict for this supported contract: every entry must match; no path traversal."""
    records = []
    source, target = Path(source), Path(target)
    for pattern in patterns:
        if Path(pattern).is_absolute() or '..' in Path(pattern).parts:
            raise ValueError('unsupported file pattern: ' + pattern)
        matches = sorted(glob.glob(str(source / pattern)))
        if not matches:
            raise FileNotFoundError(str(source / pattern))
        for match in matches:
            rel = Path(match).relative_to(source)
            copy_item(match, target / rel)
            records.append(str(rel))
    return records


class NoStaging:
    """Transfer nothing (the payload creates everything it needs)."""

    def prepare(self, task, stage, work):
        return {'forward_common': [], 'forward': []}

    def collect(self, task, work):
        return []
