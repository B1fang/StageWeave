"""Application-level execution semantics for captured DP-GEN Tasks.

This module deliberately parses a small, explicit launcher vocabulary.  It is
not a shell parser and never treats a CPU budget as evidence of an MPI world.
Unknown commands are retained as ``original_only`` payloads.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import re
import shlex
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ExecutionAnalysis:
    status: str
    reason: str
    mode: str
    launcher: str
    nodes: int | None = None
    ranks_per_node: int | None = None
    total_ranks: int | None = None
    cpus_per_rank: int | None = None
    dcus_per_rank: int | None = None
    dcus_per_node: int | None = None
    distributed: bool = False
    allow_cross_node: bool = False
    payload: str | None = None
    restart: dict[str, Any] | None = None

    def as_contract(self) -> dict[str, Any]:
        result = asdict(self)
        result["placement_policy"] = "remap" if self.status == "resolved" else "original_only"
        result["resource_status"] = "task_resolved" if self.status == "resolved" else "submission_budget_only"
        return result


_SHELL_TOKENS = (";", "&&", "||", "|", ">", "<", "\n")
_LAUNCHERS = {"srun", "mpirun", "mpiexec", "mpiexec.hydra", "torchrun"}


def _has_shell_control(command: str) -> bool:
    # A quoted token is still part of an opaque shell expression for this
    # conservative adapter.  We only support a single launcher argv.
    return any(token in command for token in _SHELL_TOKENS)


def _int_option(tokens: list[str], names: set[str]) -> int | None:
    for index, token in enumerate(tokens):
        for name in names:
            if token == name and index + 1 < len(tokens):
                try:
                    return int(tokens[index + 1])
                except ValueError:
                    return None
            if token.startswith(name + "="):
                try:
                    return int(token.split("=", 1)[1])
                except ValueError:
                    return None
            # Common short launcher spelling: -N2, -n8, -c4, -np16.
            if name.startswith("-") and not name.startswith("--") and token.startswith(name) and token != name:
                try:
                    return int(token[len(name):])
                except ValueError:
                    # A longer option such as ``-npernode`` also starts with
                    # ``-n``; leave it for the next candidate spelling.
                    continue
    return None


def _first_executable(tokens: list[str]) -> int:
    # Skip environment assignments.  We intentionally do not skip arbitrary
    # shell commands or wrappers.
    index = 0
    while index < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[index]):
        index += 1
    return index


def _payload_after_launcher(args: list[str]) -> str | None:
    """Extract the application argv from a simple launcher argv."""
    value_options = {
        "-N", "--nodes", "-n", "--ntasks", "--ntasks-per-node", "-c",
        "--cpus-per-task", "--cpus-per-proc", "--cpus-per-rank",
        "--gpus-per-task", "--gpus-per-rank", "--gres", "--mpi",
        "--nodelist", "--partition", "--mem", "--export", "--chdir",
        "-np", "--np", "--n", "-npernode", "--npernode", "--map-by",
        "--nnodes", "--nproc-per-node",
    }
    index = 0
    while index < len(args):
        token = args[index]
        if token in value_options:
            index += 2
            continue
        if any(token.startswith(option + "=") for option in value_options):
            index += 1
            continue
        if token in {"--exclusive", "--exact", "--overlap", "--cpu-bind"}:
            index += 1
            continue
        if token.startswith("-"):
            index += 1
            continue
        return " ".join(shlex.quote(value) for value in args[index:])
    return None


def _restart_body(command: str) -> tuple[str, str, str, bool] | None:
    """Extract the one approved DP-GEN restart shell shape.

    The optional ``bash -c`` and brace wrapper are accepted only as syntactic
    packaging.  No general shell grammar is attempted here.
    """
    text = command.strip()
    try:
        outer = shlex.split(text)
    except ValueError:
        outer = []
    if len(outer) == 3 and outer[0].rsplit('/', 1)[-1] in {'bash', 'sh'} and outer[1] == '-c':
        text = outer[2].strip()
    if text.startswith('{') and text.endswith('}'):
        text = text[1:-1].strip()
    if text.endswith(';'):
        text = text[:-1].rstrip()
    match = re.fullmatch(
        r"if\s+\[\s*(?P<negated>!?)\s*-f\s+(?P<file>[^\s\]]+)\s*\]\s*;\s*then\s*"
        r"(?P<true>.*?)\s*;\s*else\s*(?P<false>.*?)\s*;\s*fi",
        text, re.S,
    )
    if not match:
        return None
    restart_file = match.group('file')
    if restart_file.startswith('/') or '..' in restart_file.split('/'):
        return None
    return restart_file, match.group('true').strip(), match.group('false').strip(), bool(match.group('negated'))


def _restart_payload_signature(payload: str) -> tuple[list[str], str] | None:
    try:
        tokens = shlex.split(payload)
    except ValueError:
        return None
    found = []
    for index, token in enumerate(tokens[:-1]):
        if token in {'restart', '--restart'} and tokens[index + 1] in {'0', '1'}:
            found.append((index + 1, tokens[index + 1]))
    if len(found) != 1:
        return None
    index, value = found[0]
    signature = list(tokens)
    signature[index] = '<restart-value>'
    return signature, value


def _gres_dcu(args: list[str]) -> int | None:
    for token in args:
        value = token.split('=', 1)[1] if token.startswith('--gres=') else None
        if token == '--gres':
            # Caller only uses this helper with tokenized argv; a separate
            # value is handled by the generic scanner below.
            continue
        if value and value.startswith('dcu:'):
            try:
                return int(value.split(':', 1)[1].split(',', 1)[0])
            except ValueError:
                return None
    for index, token in enumerate(args[:-1]):
        if token == '--gres' and args[index + 1].startswith('dcu:'):
            try:
                return int(args[index + 1].split(':', 1)[1].split(',', 1)[0])
            except ValueError:
                return None
    return None


def _stage_memory_mib(resources: dict[str, Any]) -> int:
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


def _unsupported(reason: str, mode: str = "unknown", launcher: str = "shell") -> ExecutionAnalysis:
    return ExecutionAnalysis("original_only", reason, mode, launcher)


def analyze_command(command: str, resources: dict[str, Any] | None = None) -> ExecutionAnalysis:
    """Analyze one explicit launcher command without rewriting it.

    The returned status is ``resolved`` only if the command itself declares
    enough topology for safe placement.  Direct programs and shell wrappers are
    intentionally not guessed from stage CPU/GPU totals.
    """
    resources = resources or {}
    if not isinstance(command, str) or not command.strip():
        return _unsupported("empty command")
    # DP-GEN's supported restart form is a small, explicit template.  Parse it
    # before the generic shell-control guard so the branch semantics survive.
    restart_parts = _restart_body(command)
    if restart_parts is not None:
        restart_file, true_command, false_command, negated = restart_parts
        true_analysis = analyze_command(true_command, resources)
        false_analysis = analyze_command(false_command, resources)
        if true_analysis.status != 'resolved' or false_analysis.status != 'resolved':
            return _unsupported('restart template branches are not both supported explicit launchers')
        topology = (true_analysis.nodes, true_analysis.ranks_per_node,
                    true_analysis.total_ranks, true_analysis.cpus_per_rank,
                    true_analysis.dcus_per_rank, true_analysis.dcus_per_node,
                    true_analysis.launcher)
        false_topology = (false_analysis.nodes, false_analysis.ranks_per_node,
                          false_analysis.total_ranks, false_analysis.cpus_per_rank,
                          false_analysis.dcus_per_rank, false_analysis.dcus_per_node,
                          false_analysis.launcher)
        true_sig = _restart_payload_signature(true_analysis.payload or '')
        false_sig = _restart_payload_signature(false_analysis.payload or '')
        if topology != false_topology or true_sig is None or false_sig is None:
            return _unsupported('restart branches differ in topology or lack a single restart value')
        if true_sig[0] != false_sig[0] or {true_sig[1], false_sig[1]} != {'0', '1'}:
            return _unsupported('restart branches must differ only by restart value 0/1')
        return ExecutionAnalysis(
            'resolved', 'validated DP-GEN restart launcher template', true_analysis.mode,
            true_analysis.launcher, true_analysis.nodes, true_analysis.ranks_per_node,
            true_analysis.total_ranks, true_analysis.cpus_per_rank,
            true_analysis.dcus_per_rank, true_analysis.dcus_per_node,
            true_analysis.distributed, true_analysis.allow_cross_node, None,
            {'file': restart_file, 'true_payload': true_analysis.payload,
             'false_payload': false_analysis.payload, 'true_value': true_sig[1],
             'false_value': false_sig[1], 'negated_file_test': negated,
             'original_command': command},
        )
    if _has_shell_control(command):
        if re.search(r"\b(?:srun|mpirun|mpiexec(?:\.hydra)?|torchrun)\b", command):
            return ExecutionAnalysis("reject", "opaque shell wrapper contains a launcher; refusing nested launcher", "unknown", "shell")
        return _unsupported("shell sequencing or composite payload requires original execution")
    try:
        tokens = shlex.split(command)
    except ValueError as error:
        return _unsupported(f"command is not safely tokenizable: {error}")
    index = _first_executable(tokens)
    if index >= len(tokens):
        return _unsupported("command contains no executable")
    executable = tokens[index]
    name = executable.rsplit("/", 1)[-1]
    if name in {"bash", "sh", "zsh", "env", "python", "python3", "perl"}:
        return _unsupported("shell/interpreter wrapper is not a supported topology declaration", launcher="shell")
    if name not in _LAUNCHERS:
        return _unsupported("direct executable does not declare per-task CPU/rank topology", mode="direct", launcher="direct")

    args = tokens[index + 1 :]
    if name == "srun":
        nodes = _int_option(args, {"-N", "--nodes"}) or 1
        ranks_node = _int_option(args, {"--ntasks-per-node"})
        total = _int_option(args, {"-n", "--ntasks"})
        cpus = _int_option(args, {"-c", "--cpus-per-task"})
        if ranks_node is None and total is not None:
            if total % nodes:
                return _unsupported("srun total ranks are not divisible by declared nodes", mode="mpi", launcher="srun")
            ranks_node = total // nodes
        if total is None and ranks_node is not None:
            total = nodes * ranks_node
        gpus_rank = _int_option(args, {"--gpus-per-task", "--gpus-per-rank"})
        dcu_node = _gres_dcu(args)
        if nodes < 1 or not ranks_node or not total or not cpus:
            return _unsupported("srun must explicitly declare nodes, ranks and cpus-per-task", mode="mpi", launcher="srun")
        payload = _payload_after_launcher(args)
        if not payload:
            return _unsupported("srun has no application payload", mode="mpi", launcher="srun")
        return ExecutionAnalysis("resolved", "explicit srun topology", "mpi", "srun", nodes, ranks_node, total, cpus,
                                 gpus_rank, dcu_node, nodes > 1 or total > 1, nodes > 1, payload)

    if name in {"mpirun", "mpiexec", "mpiexec.hydra"}:
        total = _int_option(args, {"-n", "-np", "--np", "--n"})
        ranks_node = _int_option(args, {"-npernode", "--npernode", "--map-by"})
        nodes = _int_option(args, {"-N", "--hostfile-nodes", "--nnodes"}) or int(resources.get("number_node", 1))
        cpus = _int_option(args, {"--cpus-per-proc", "--cpus-per-rank"})
        if ranks_node is None and total is not None and nodes and total % nodes == 0:
            ranks_node = total // nodes
        if not total or not ranks_node or not cpus:
            return _unsupported("MPI launcher must explicitly declare total ranks, ranks per node and cpus per rank", mode="mpi", launcher=name)
        payload = _payload_after_launcher(args)
        if not payload:
            return _unsupported("MPI launcher has no application payload", mode="mpi", launcher=name)
        return ExecutionAnalysis("resolved", "explicit MPI topology", "mpi", name, nodes, ranks_node, total, cpus,
                                 None, None, nodes > 1 or total > 1, nodes > 1, payload)

    # torchrun calls each worker a process rather than an MPI rank.  We retain
    # the same topology fields so the scheduler can account for workers.
    nodes = _int_option(args, {"--nnodes"}) or 1
    ranks_node = _int_option(args, {"--nproc-per-node"})
    cpus = _int_option(args, {"--cpus-per-task"})
    if not ranks_node or not cpus:
        return _unsupported("torchrun must explicitly declare nproc-per-node and cpus-per-task", mode="ddp", launcher="torchrun")
    payload = _payload_after_launcher(args)
    if not payload:
        return _unsupported("torchrun has no application payload", mode="ddp", launcher="torchrun")
    return ExecutionAnalysis("resolved", "explicit torchrun worker topology", "ddp", "torchrun", nodes,
                             ranks_node, nodes * ranks_node, cpus, None, None, nodes > 1 or ranks_node > 1, nodes > 1,
                             payload)


def normalize_task_fields(command: str, resources: dict[str, Any]) -> tuple[ExecutionAnalysis, dict[str, Any]]:
    """Return execution contract and fields suitable for ``TaskSpec``."""
    analysis = analyze_command(command, resources)
    if analysis.status == "resolved":
        budget_nodes = int(resources.get("number_node", 1))
        budget_cpus = int(resources.get("cpu_per_node", 1))
        if analysis.nodes and analysis.nodes > budget_nodes:
            analysis = replace(analysis, status="reject",
                               reason=f"command requests {analysis.nodes} nodes but stage budget has {budget_nodes}")
        elif analysis.ranks_per_node and analysis.cpus_per_rank:
            required = analysis.ranks_per_node * analysis.cpus_per_rank
            if required > budget_cpus:
                analysis = replace(analysis, status="reject",
                                   reason=f"command requests {required} CPU/node but stage budget has {budget_cpus}")
        if analysis.dcus_per_rank or analysis.dcus_per_node:
            budget_gpu = int(resources.get("gpu_per_node", 0))
            dcu_need = analysis.dcus_per_node or analysis.dcus_per_rank or 0
            if dcu_need > budget_gpu:
                analysis = replace(analysis, status="reject",
                                   reason=f"command requests {dcu_need} DCU/node but stage budget has {budget_gpu}/node")
    execution = analysis.as_contract()
    execution["stage_budget"] = {
        "number_node": int(resources.get("number_node", 1)),
        "cpu_per_node": int(resources.get("cpu_per_node", 1)),
        "gpu_per_node": int(resources.get("gpu_per_node", 0)),
        "memory_per_node_mib": _stage_memory_mib(resources),
        "group_size": resources.get("group_size"),
        "para_deg": resources.get("para_deg", 1),
    }
    fields: dict[str, Any] = {"execution_mode": analysis.mode,
                              "placement_policy": "remap" if analysis.status == "resolved" else ("reject" if analysis.status == "reject" else "original_only"),
                              "total_ranks": analysis.total_ranks or 0,
                              "dcus_per_rank": analysis.dcus_per_rank or 0,
                              "dcus_per_node": analysis.dcus_per_node or 0}
    if analysis.status == "resolved":
        fields.update(nodes=analysis.nodes or 1, ranks_per_node=analysis.ranks_per_node or 1,
                      cpus_per_rank=analysis.cpus_per_rank or 1,
                      launcher=analysis.launcher, distributed=analysis.distributed,
                      memory_per_node_mib=_stage_memory_mib(resources),
                      dcus_per_node=analysis.dcus_per_node or analysis.dcus_per_rank or 0)
    return analysis, {"execution": execution, **fields}


def select_payload(execution: dict[str, Any], workdir: str | Path,
                   fallback_dir: str | Path | None = None) -> tuple[str, str | None]:
    """Select one validated restart branch after files are staged."""
    restart = execution.get('restart')
    if not restart:
        return execution.get('payload') or '', None
    marker = Path(workdir) / restart['file']
    if not marker.is_file() and fallback_dir is not None:
        marker = Path(fallback_dir) / restart['file']
    condition = marker.is_file()
    if restart.get('negated_file_test'):
        condition = not condition
    if condition:
        return restart['true_payload'], restart['true_value']
    return restart['false_payload'], restart['false_value']
