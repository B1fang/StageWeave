"""DP-GEN command templates -> generic launch plans.

DP-GEN wraps model-deviation commands in a restart template::

    { if [ ! -f <marker> ]; then <cmd> -v restart 0; else <cmd> -v restart 1; fi }

This module recognises exactly that shape, analyses both branches with the
generic launcher parser and, when they share one topology and differ only by
the restart value, emits a generic ``conditional`` launch plan (payload chosen
by a marker file).  Everything else is delegated to the generic parser.
"""
from __future__ import annotations

from dataclasses import replace
import re
import shlex
from typing import Any

from ...runtime.launch import ExecutionAnalysis, analyze_command
from ..dpdispatcher.resources import task_fields


def restart_template(command: str) -> tuple[str, str, str, bool] | None:
    """Return ``(marker, then_branch, else_branch, negated)`` or ``None``.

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
    marker = match.group('file')
    if marker.startswith('/') or '..' in marker.split('/'):
        return None
    return marker, match.group('true').strip(), match.group('false').strip(), bool(match.group('negated'))


def _restart_signature(payload: str) -> tuple[list[str], str] | None:
    try:
        tokens = shlex.split(payload)
    except ValueError:
        return None
    found = [(i + 1, tokens[i + 1]) for i, token in enumerate(tokens[:-1])
             if token in {'restart', '--restart'} and tokens[i + 1] in {'0', '1'}]
    if len(found) != 1:
        return None
    index, value = found[0]
    signature = list(tokens)
    signature[index] = '<restart-value>'
    return signature, value


def _topology(a: ExecutionAnalysis):
    return (a.nodes, a.ranks_per_node, a.total_ranks, a.cpus_per_rank,
            a.dcus_per_rank, a.dcus_per_node, a.launcher)


def analyze_dpgen_command(command: str, resources: dict[str, Any] | None = None) -> ExecutionAnalysis:
    """Generic launcher analysis plus DP-GEN's restart template."""
    resources = resources or {}
    default_nodes = int(resources.get('number_node', 1))
    parts = restart_template(command) if isinstance(command, str) else None
    if parts is None:
        return analyze_command(command, default_nodes=default_nodes)
    marker, then_cmd, else_cmd, negated = parts
    then_a = analyze_command(then_cmd, default_nodes=default_nodes)
    else_a = analyze_command(else_cmd, default_nodes=default_nodes)
    unsupported = lambda reason: ExecutionAnalysis('original_only', reason, 'unknown', 'shell')
    if then_a.status != 'resolved' or else_a.status != 'resolved':
        return unsupported('restart template branches are not both supported explicit launchers')
    then_sig = _restart_signature(then_a.payload or '')
    else_sig = _restart_signature(else_a.payload or '')
    if _topology(then_a) != _topology(else_a) or then_sig is None or else_sig is None:
        return unsupported('restart branches differ in topology or lack a single restart value')
    if then_sig[0] != else_sig[0] or {then_sig[1], else_sig[1]} != {'0', '1'}:
        return unsupported('restart branches must differ only by restart value 0/1')
    # ``if [ -f m ]`` runs THEN when the marker exists; ``if [ ! -f m ]`` the reverse.
    if negated:
        present, absent = (else_a, else_sig), (then_a, then_sig)
    else:
        present, absent = (then_a, then_sig), (else_a, else_sig)
    conditional = {'marker': marker,
                   'when_present': present[0].payload, 'when_absent': absent[0].payload,
                   'present_label': 'restart=' + present[1][1], 'absent_label': 'restart=' + absent[1][1],
                   'template': 'dpgen_restart', 'original_command': command}
    return replace(then_a, reason='validated DP-GEN restart launcher template',
                   payload=None, conditional=conditional)


def normalize_task_fields(command: str, resources: dict[str, Any]):
    """DP-GEN command + DPDispatcher resources -> ``(analysis, TaskSpec fields)``."""
    return task_fields(analyze_dpgen_command(command, resources), resources)
