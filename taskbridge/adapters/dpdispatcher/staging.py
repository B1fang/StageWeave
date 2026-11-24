"""DPDispatcher shared-filesystem file contract as a Runtime staging plug-in.

``task.contract`` keys: ``work_base``, ``forward_common_files``,
``forward_files``, ``backward_files`` (DPDispatcher's own vocabulary).
"""
from ...runtime.staging import contract_copy


class DispatcherStaging:
    """DPDispatcher shared-filesystem file contract."""

    def prepare(self, task, stage, work):
        contract = task.contract or {}
        common = (contract_copy(contract['work_base'], stage, contract.get('forward_common_files', []))
                  if contract.get('work_base') else [])
        forward = contract_copy(task.cwd, work, contract.get('forward_files', []))
        return {'forward_common': common, 'forward': forward}

    def collect(self, task, work):
        contract = task.contract or {}
        backward = contract_copy(work, task.cwd, contract.get('backward_files', []))
        return backward
