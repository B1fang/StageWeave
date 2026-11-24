#!/usr/bin/env python3
"""Offline audit for the P4 scheduling scalability anomalies.

The audit deliberately consumes only persisted allocation, lifecycle, adapter,
and native-reference files.  It does not infer hardware utilization from a
Slurm GRES reservation and it never changes a scheduler or reruns a workload.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter
from pathlib import Path


def lines(path: Path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def allocation(path: Path):
    text = path.read_text() if path.exists() else ""
    def one(name, default=None):
        m = re.search(rf"{name}=([^,\s]+)", text)
        return m.group(1) if m else default
    def tres(prefix):
        row = next((line for line in text.splitlines() if line.strip().startswith(prefix + "=")), "")
        m = re.search(r"cpu=(\d+).*?mem=([^,]+).*?gres/dcu=(\d+)", row)
        return {"cpus": int(m.group(1)), "memory": m.group(2), "dcus": int(m.group(3))} if m else None
    node = re.search(r"NodeList=([^\s]+)", text)
    return {
        "requested": tres("ReqTRES"),
        "allocated": tres("AllocTRES"),
        "node": node.group(1) if node else None,
        "start_time": one("StartTime"),
    }


def intervals(case: Path):
    rows = lines(case / "stageweave" / "lifecycle.jsonl")
    start = {r["task_id"]: r for r in rows if r.get("kind") == "task_started"}
    finish = {r["task_id"]: r for r in rows if r.get("kind") == "task_finished"}
    result = []
    for task, row in start.items():
        if task not in finish:
            continue
        result.append({"task_id": task, "start": row["time"], "end": finish[task]["time"], "resources": row["resources"], "free_after": row.get("free_after", row.get("free")), "free_before": row.get("free_before"), "capacity": row.get("capacity"), "free_semantics": row.get("free_semantics", "legacy_unspecified")})
    return result


def occupancy(items):
    boundaries = sorted({x["start"] for x in items} | {x["end"] for x in items})
    segments = []
    for left, right in zip(boundaries, boundaries[1:]):
        if right <= left:
            continue
        active = [x for x in items if x["start"] <= left and x["end"] >= right]
        used = {k: sum(x["resources"][k] for x in active) for k in ("cpus", "memory_mib", "dcus")}
        segments.append({"start": left, "end": right, "duration_s": right - left, "active": [x["task_id"] for x in active], "used": used})
    return segments


def native_md_loops(case: Path):
    values = []
    for path in (case / "native_reference" / "iter.000000" / "01.model_devi").glob("task.*/model_devi.log"):
        matches = re.findall(r"Loop time of ([0-9.]+)", path.read_text(errors="ignore"))
        if matches:
            values.append(float(matches[-1]))
    return values


def stage_summary(case: Path):
    items = intervals(case)
    segs = occupancy(items)
    capacities = Counter()
    legacy_observations = Counter()
    for item in items:
        if item.get("capacity"):
            capacities[tuple(item["capacity"][k] for k in ("cpus", "memory_mib", "dcus"))] += 1
        else:
            free = item.get("free_after") or {}
            # Legacy ``free`` is written after launch.  It cannot be added to
            # the current task request to recover total capacity because other
            # Tasks may already be running.
            legacy_observations[tuple(item["resources"][k] + free.get(k, 0) for k in ("cpus", "memory_mib", "dcus"))] += 1
    effective = list(capacities.most_common(1)[0][0]) if capacities else None
    max_active = max((len(s["active"]) for s in segs), default=0)
    max_used = {k: max((s["used"][k] for s in segs), default=0) for k in ("cpus", "memory_mib", "dcus")}
    first = min((x["start"] for x in items), default=None)
    last = max((x["end"] for x in items), default=None)
    by_kind = {}
    for kind in ("train", "md", "fp"):
        vals = [x["end"] - x["start"] for x in items if f".{kind}." in x["task_id"]]
        by_kind[kind] = {"count": len(vals), "sum_s": sum(vals), "mean_s": statistics.mean(vals) if vals else None, "min_s": min(vals) if vals else None, "max_s": max(vals) if vals else None}
    adapter = lines(case / "stageweave" / "adapter_events.jsonl")
    fp_registered = {str(e.get("system")): e["time"] for e in adapter if e.get("kind") == "fp_registered"}
    md_last = {}
    fp_start = {}
    for x in items:
        m = re.search(r"\.md\.task\.(\d+)\.", x["task_id"])
        if m:
            md_last[m.group(1)] = max(md_last.get(m.group(1), 0), x["end"])
        m = re.search(r"\.fp\.task\.(\d+)\.", x["task_id"])
        if m:
            fp_start.setdefault(m.group(1), x["start"])
    systems = []
    for sid in sorted(md_last, key=int):
        reg = fp_registered.get(str(int(sid)), fp_registered.get(sid))
        systems.append({"system": int(sid), "md_last_s": md_last[sid], "fp_registered_s": reg, "fp_started_s": fp_start.get(sid), "select_wait_s": (reg - md_last[sid]) if reg is not None else None, "fp_registration_to_start_s": (fp_start.get(sid) - reg) if reg is not None and sid in fp_start else None})
    epoch_rows = lines(case / "stageweave" / "event_epochs.jsonl")
    epoch_fields = sorted({k for e in epoch_rows for k in e.keys()})
    semantics=Counter(x.get("free_semantics", "legacy_unspecified") for x in items)
    return {"allocation": allocation(case / "allocation.txt"), "task_count": len(items), "effective_capacity_inferred": {"cpus": effective[0], "memory_mib": effective[1], "dcus": effective[2]} if effective else None, "capacity_evidence": "explicit_task_capacity" if capacities else "unavailable_legacy_free_is_post_start", "capacity_samples": [{"capacity": list(k), "count": v} for k, v in capacities.items()], "legacy_request_plus_free_observations": [{"observation": list(k), "count": v} for k, v in legacy_observations.items()], "free_semantics": dict(semantics), "max_active_tasks": max_active, "max_reserved": max_used, "first_start": first, "last_finish": last, "span_s": (last - first) if first is not None else None, "by_kind": by_kind, "systems": systems, "epoch_record_fields": epoch_fields, "epoch_count": len(epoch_rows), "occupancy": segs}


def audit_case(case: Path):
    metrics = json.loads((case / "P4_1170724_METRICS.json").read_text())
    sw = stage_summary(case)
    loops = native_md_loops(case)
    native = metrics.get("native", {})
    req = (sw.get("allocation") or {}).get("requested") or {}
    eff = sw.get("effective_capacity_inferred") or {}
    mismatch = None if not (req and eff) else bool(req.get("dcus") != eff.get("dcus") or req.get("cpus") != eff.get("cpus"))
    return {"case": case.name, "stageweave": sw, "native": {"makespan_s": native.get("makespan_s"), "by_mode": native.get("by_mode", {}), "md_loop_s": {"count": len(loops), "sum_s": sum(loops), "mean_s": statistics.mean(loops) if loops else None, "min_s": min(loops) if loops else None, "max_s": max(loops) if loops else None}}, "capacity_mismatch": mismatch, "epoch_selection_evidence": "absent" if not {"selected", "ready", "resources"}.intersection(sw["epoch_record_fields"]) else "present"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", nargs="+", type=Path)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    result = {"cases": [audit_case(c) for c in args.cases], "limitations": ["The saved event_epochs.jsonl contains only event lists; it does not persist ResourcePacking candidate combinations or per-epoch resource snapshots.", "GPU monitor counters are intentionally not used as hardware utilization measurements.", "Without Slurm step accounting retained per historical run, queue time cannot be separated from application and node interference beyond persisted controller/lifecycle timestamps."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True))
    print(json.dumps([{"case": c["case"], "requested": c["stageweave"]["allocation"]["requested"], "effective": c["stageweave"]["effective_capacity_inferred"], "max_active": c["stageweave"]["max_active_tasks"], "sw_span_s": c["stageweave"]["span_s"], "native_s": c["native"]["makespan_s"], "capacity_mismatch": c["capacity_mismatch"], "native_md_mean_s": c["native"]["md_loop_s"]["mean_s"]} for c in result["cases"]], indent=2))


if __name__ == "__main__":
    main()
