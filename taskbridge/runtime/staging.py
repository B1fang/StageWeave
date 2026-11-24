"""Pluggable file staging for Runtimes.

A staging object moves a Task's inputs into its isolated execution directory
before the Step and its outputs back afterwards.  Runtimes call only
``prepare(task, stage, work)`` and ``collect(task, work)``; the file contract
format belongs to the application Adapter.

:class:`DispatcherStaging` implements the DPDispatcher contract
(``work_base``/``forward_common_files``/``forward_files``/``backward_files``
plus the optional restart marker declared in ``contract['execution']``).
:class:`NoStaging` runs the Task in place (``work`` is the native cwd's copy
with nothing transferred).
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
    def prepare(self, task, stage, work):
        return {'forward_common': [], 'forward': []}

    def collect(self, task, work):
        return []


class DispatcherStaging:
    """DPDispatcher shared-filesystem file contract."""

    def prepare(self, task, stage, work):
        contract = task.contract or {}
        common = (contract_copy(contract['work_base'], stage, contract.get('forward_common_files', []))
                  if contract.get('work_base') else [])
        forward = contract_copy(task.cwd, work, contract.get('forward_files', []))
        restart = contract.get('execution', {}).get('restart')
        if restart and (Path(task.cwd) / restart['file']).is_file() and not (Path(work) / restart['file']).is_file():
            # The native shared workdir keeps this marker even when it is not a
            # forward file; stage it so the restart branch is evaluated in the
            # actual execution cwd.
            contract_copy(task.cwd, work, [restart['file']])
        return {'forward_common': common, 'forward': forward}

    def collect(self, task, work):
        contract = task.contract or {}
        backward = contract_copy(work, task.cwd, contract.get('backward_files', []))
        restart = contract.get('execution', {}).get('restart')
        if restart and (Path(work) / restart['file']).is_file():
            contract_copy(work, task.cwd, [restart['file']])
            backward.append(restart['file'])
        return backward
