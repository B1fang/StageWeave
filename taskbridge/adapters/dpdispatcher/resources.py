"""Translate a DPDispatcher ``resources`` dict and a launch analysis into
generic ``TaskSpec`` topology fields.

DPDispatcher vocabulary (``number_node``, ``cpu_per_node``, ``gpu_per_node``,
``memory_size``, ``group_size``, ``para_deg``) stops here; the scheduler and
runtimes only see TaskSpec fields and the launch plan.
"""
from __future__ import annotations

from dataclasses import replace
import re
from typing import Any

from ...runtime.launch import ExecutionAnalysis


def stage_memory_mib(resources: dict[str, Any]) -> int:
    value = resources.get("memory_per_node_mib")
    if value is not None:
        return int(value)
    value = resources.get("memory_size")
    if value is None:
        return 0
    if isinstance(value, str):
        match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGTP]?)i?B?\s*", value, re.I)
        if not match:
            return 0
        number, unit = float(match.group(1)), match.group(2).upper()
        factor = {"": 1 / (1024 * 1024), "K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024}[unit]
        return int(number * factor)
    # DP-GEN configurations historically use memory_size in GiB.
    return int(float(value) * 1024)


def stage_budget(resources: dict[str, Any]) -> dict[str, Any]:
    return {
        "number_node": int(resources.get("number_node", 1)),
        "cpu_per_node": int(resources.get("cpu_per_node", 1)),
        "gpu_per_node": int(resources.get("gpu_per_node", 0)),
        "memory_per_node_mib": stage_memory_mib(resources),
        "group_size": resources.get("group_size"),
        "para_deg": resources.get("para_deg", 1),
    }


def check_budget(analysis: ExecutionAnalysis, resources: dict[str, Any]) -> ExecutionAnalysis:
    """Reject a resolved topology that exceeds the DPDispatcher stage budget."""
    if analysis.status != "resolved":
        return analysis
    budget = stage_budget(resources)
    if analysis.nodes and analysis.nodes > budget["number_node"]:
        return replace(analysis, status="reject",
                       reason=f"command requests {analysis.nodes} nodes but stage budget has {budget['number_node']}")
    if analysis.ranks_per_node and analysis.cpus_per_rank:
        required = analysis.ranks_per_node * analysis.cpus_per_rank
        if required > budget["cpu_per_node"]:
            return replace(analysis, status="reject",
                           reason=f"command requests {required} CPU/node but stage budget has {budget['cpu_per_node']}")
    dcu_need = analysis.dcus_per_node or analysis.dcus_per_rank or 0
    if dcu_need and dcu_need > budget["gpu_per_node"]:
        return replace(analysis, status="reject",
                       reason=f"command requests {dcu_need} DCU/node but stage budget has {budget['gpu_per_node']}/node")
    return analysis


def task_fields(analysis: ExecutionAnalysis, resources: dict[str, Any]) -> tuple[ExecutionAnalysis, dict[str, Any]]:
    """Return ``(analysis, fields)``: TaskSpec keyword fields plus the launch
    plan under ``fields['execution']``."""
    analysis = check_budget(analysis, resources)
    execution = analysis.as_contract()
    execution["stage_budget"] = stage_budget(resources)
    fields: dict[str, Any] = {
        "execution_mode": analysis.mode,
        "placement_policy": ("remap" if analysis.status == "resolved"
                             else "reject" if analysis.status == "reject" else "original_only"),
        "placement_reason": analysis.reason if analysis.status == "reject" else "",
        "total_ranks": analysis.total_ranks or 0,
        "dcus_per_rank": analysis.dcus_per_rank or 0,
        "dcus_per_node": analysis.dcus_per_node or 0,
    }
    if analysis.status == "resolved":
        fields.update(nodes=analysis.nodes or 1, ranks_per_node=analysis.ranks_per_node or 1,
                      cpus_per_rank=analysis.cpus_per_rank or 1,
                      launcher=analysis.launcher, distributed=analysis.distributed,
                      memory_per_node_mib=stage_memory_mib(resources),
                      dcus_per_node=analysis.dcus_per_node or analysis.dcus_per_rank or 0)
    return analysis, {"execution": execution, **fields}
