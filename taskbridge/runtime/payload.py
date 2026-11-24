"""Small helpers for executing an already captured shell payload.

The payload is deliberately written byte-for-byte to a script.  This is not a
shell parser: it gives the shell the same complete command that the application
produced, while keeping the Runtime from concatenating redirections onto the
command and changing its ``;``/``&&``/``if`` semantics.
"""

from pathlib import Path
import shlex


def write_payload_script(path, payload, *, stdout=None, stderr=None):
    if not isinstance(payload, str) or not payload.strip():
        raise ValueError("empty execution payload")
    path = Path(path)
    lines = ["#!/bin/bash"]
    if stdout is not None:
        if stderr is None or str(stderr) == str(stdout):
            lines.append(f"exec > {shlex.quote(str(stdout))} 2>&1")
        else:
            lines.append(f"exec > {shlex.quote(str(stdout))} 2> {shlex.quote(str(stderr))}")
    lines.append(payload)
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o700)
    return path
