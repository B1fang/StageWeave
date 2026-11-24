"""Replay the first Joint ResourcePacking decision from a saved epoch log.

The log contains the complete ready queue, per-task priorities, and resource
snapshot, so this replay does not execute a task or infer a missing duration.
"""
import json
import sys
from types import SimpleNamespace
from pathlib import Path

from taskbridge.rulebased import ResourcePacking
from taskbridge.slurm import Resources


def main(source, output):
    epoch = json.loads(Path(source).read_text())
    ready = epoch["ready"]
    ranked = [{"task": SimpleNamespace(id=task_id),
               "score": epoch["priorities"][task_id]["score"]}
              for task_id in ready]
    free = Resources(**epoch["resources"]["free_before"])
    request = lambda task: Resources(4, 8192, 1 if ".md." in task.id else 0)
    packer = ResourcePacking(request)
    after = [x["task"].id for x in packer.select(ranked, free)]
    old = list(epoch["selected"])

    def objective(ids):
        rows = [x for x in ranked if x["task"].id in ids]
        used = {k: sum(request(x["task"]).__dict__[k] for x in rows)
                for k in ("cpus", "memory_mib", "dcus")}
        util = sum(used[k] / max(getattr(free, k), 1)
                   for k in ("cpus", "memory_mib", "dcus"))
        return {"priority_sum": sum(x["score"] for x in rows),
                "resource_utility": util,
                "task_count": len(rows),
                "combined": sum(x["score"] for x in rows) + .1 * util + .001 * len(rows),
                "used": used}

    result = {
        "source": str(source), "epoch": epoch.get("epoch"),
        "ready_count": len(ready), "old_selected": old,
        "replayed_selected": after,
        "old_objective": objective(old), "replayed_objective": objective(after),
        "old_ready_ranks": [ready.index(x) for x in old],
        "replayed_ready_ranks": [ready.index(x) for x in after],
        "limitation": None,
    }
    Path(output).write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
