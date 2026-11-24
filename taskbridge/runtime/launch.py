"""Launch plans: explicit launcher-topology parsing and payload selection.

``analyze_command`` parses a small, explicit launcher vocabulary (``srun``,
``mpirun``/``mpiexec``, ``torchrun``).  It is not a shell parser and never
treats a CPU budget as evidence of an MPI world; unknown commands stay
``original_only`` payloads.

The result's ``as_contract()`` is the *launch plan* a Runtime reads from
``task.contract['execution']``:

* ``status`` — ``resolved`` | ``original_only`` | ``reject``
* ``launcher``, ``payload`` — the application argv after the launcher
* ``conditional`` (optional) — choose the payload by a marker file::

      {'marker': 'rel/path', 'when_present': payload, 'when_absent': payload,
       'present_label': str, 'absent_label': str}

  Runtimes stage the marker in and out with the Task.  Adapters build
  conditional plans from application command templates.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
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
    conditional: dict[str, Any] | None = None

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


def _gres_count(args: list[str], gres: str = 'dcu') -> int | None:
    for token in args:
        value = token.split('=', 1)[1] if token.startswith('--gres=') else None
        if token == '--gres':
            # Caller only uses this helper with tokenized argv; a separate
            # value is handled by the generic scanner below.
            continue
        if value and value.startswith(gres + ':'):
            try:
                return int(value.split(':', 1)[1].split(',', 1)[0])
            except ValueError:
                return None
    for index, token in enumerate(args[:-1]):
        if token == '--gres' and args[index + 1].startswith(gres + ':'):
            try:
                return int(args[index + 1].split(':', 1)[1].split(',', 1)[0])
            except ValueError:
                return None
    return None


def _unsupported(reason: str, mode: str = "unknown", launcher: str = "shell") -> ExecutionAnalysis:
    return ExecutionAnalysis("original_only", reason, mode, launcher)


def analyze_command(command: str, *, default_nodes: int = 1, gres: str = 'dcu') -> ExecutionAnalysis:
    """Analyze one explicit launcher command without rewriting it.

    The returned status is ``resolved`` only if the command itself declares
    enough topology for safe placement.  Direct programs and shell wrappers are
    intentionally not guessed from CPU/GPU budgets.  ``default_nodes`` is used
    only for MPI launchers that do not state a node count; ``gres`` names the
    accelerator GRES counted from ``--gres``.
    """
    if not isinstance(command, str) or not command.strip():
        return _unsupported("empty command")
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
        dcu_node = _gres_count(args, gres)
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
        nodes = _int_option(args, {"-N", "--hostfile-nodes", "--nnodes"}) or int(default_nodes)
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


def select_payload(execution: dict[str, Any], workdir: str | Path,
                   fallback_dir: str | Path | None = None) -> tuple[str, str | None]:
    """Return ``(payload, label)`` for a launch plan after files are staged."""
    conditional = execution.get('conditional')
    if not conditional:
        return execution.get('payload') or '', None
    marker = Path(workdir) / conditional['marker']
    if not marker.is_file() and fallback_dir is not None:
        marker = Path(fallback_dir) / conditional['marker']
    if marker.is_file():
        return conditional['when_present'], conditional.get('present_label')
    return conditional['when_absent'], conditional.get('absent_label')


def stage_marker_in(execution: dict[str, Any], native_cwd: str | Path, work: str | Path) -> None:
    """Copy a conditional plan's marker into the execution directory, if it
    exists natively and was not staged, so the branch is chosen in ``work``."""
    from .staging import contract_copy
    conditional = (execution or {}).get('conditional')
    if conditional and (Path(native_cwd) / conditional['marker']).is_file() \
            and not (Path(work) / conditional['marker']).is_file():
        contract_copy(native_cwd, work, [conditional['marker']])


def stage_marker_out(execution: dict[str, Any], work: str | Path, native_cwd: str | Path) -> list[str]:
    """Publish a marker the payload created back to the native directory."""
    from .staging import contract_copy
    conditional = (execution or {}).get('conditional')
    if conditional and (Path(work) / conditional['marker']).is_file():
        contract_copy(work, native_cwd, [conditional['marker']])
        return [conditional['marker']]
    return []
