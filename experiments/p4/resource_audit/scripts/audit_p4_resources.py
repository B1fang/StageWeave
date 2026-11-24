#!/usr/bin/env python3
"""Offline resource and scheduling audit for a saved StageWeave P4 run."""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

KEYS = ("cpus", "memory_mib", "dcus")


@dataclass(frozen=True)
class Interval:
    task_id: str
    start: float
    end: float
    resources: dict


def jsonl(path):
    if not path or not path.exists():
        return []
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def metadata(path):
    con = sqlite3.connect(path)
    rows = con.execute("SELECT id,spec,deps FROM tasks ORDER BY rowid").fetchall()
    specs = {i: json.loads(s) for i, s, _ in rows}
    deps = {i: json.loads(d) for i, _, d in rows}
    futures = con.execute("SELECT id,depends_on,state,expected_kind,version FROM future_scopes ORDER BY id").fetchall()
    version = con.execute("SELECT value FROM graph_meta WHERE key='version'").fetchone()
    con.close()
    return specs, deps, futures, int(version[0]) if version else None


def intervals(rows):
    starts, result = {}, []
    for row in rows:
        if row.get("kind") == "task_started":
            starts[row["task_id"]] = row
        elif row.get("kind") == "task_finished" and row["task_id"] in starts:
            start = starts.pop(row["task_id"])
            result.append(Interval(row["task_id"], float(start["time"]), float(row["time"]), dict(start["resources"])))
    return result


def usage_at(items, time):
    used = {k: 0 for k in KEYS}
    active = []
    for item in items:
        if item.start <= time < item.end:
            active.append(item.task_id)
            for key in KEYS:
                used[key] += item.resources[key]
    return used, active


def fits(request, free):
    return all(request[key] <= free[key] for key in KEYS)


def subtract(a, b):
    return {key: a[key] - b[key] for key in KEYS}


def ready_from_snapshot(snapshot, deps):
    states = {row[0]: row[1] for row in snapshot.get("graph", {}).get("tasks", [])}
    return [task for task, state in states.items() if state == "pending" and all(states.get(dep) == "succeeded" for dep in deps.get(task, []))]


def gpu_summary(path):
    values = []
    for row in jsonl(path):
        try:
            payload = json.loads(row.get("stdout", "{}"))
        except json.JSONDecodeError:
            continue
        for metrics in payload.values():
            try:
                values.append((float(metrics["HCU use (%)"]), float(metrics["vram Total Used Memory (MiB)"])))
            except (KeyError, TypeError, ValueError):
                pass
    return {
        "samples": len(values),
        "max_hcu_use_pct": max((x[0] for x in values), default=None),
        "mean_hcu_use_pct": sum(x[0] for x in values) / len(values) if values else None,
        "max_vram_used_mib": max((x[1] for x in values), default=None),
        "interpretation": "diagnostic counter only; Slurm DCU reservation is not hardware utilization",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", type=Path)
    parser.add_argument("--gpu-timeseries", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cpus", type=int, default=16)
    parser.add_argument("--memory-mib", type=int, default=40960)
    parser.add_argument("--dcus", type=int, default=2)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = jsonl(args.case / "lifecycle.jsonl")
    epochs = jsonl(args.case / "event_epochs.jsonl")
    adapter = jsonl(args.case / "adapter_events.jsonl")
    specs, deps, futures, final_version = metadata(args.case / "manager.sqlite")
    tasks = intervals(rows)
    if not tasks:
        raise SystemExit("no completed task intervals")
    first, last = min(x.start for x in tasks), max(x.end for x in tasks)
    wall = last - first
    capacity = {"cpus": args.cpus, "memory_mib": args.memory_mib, "dcus": args.dcus}
    request = {x.task_id: x.resources for x in tasks}
    finish = {x.task_id: x.end for x in tasks}
    registration = {"iter0.train": first}
    for event in adapter:
        if event.get("kind") == "fp_registered":
            registration[f"iter0.fp.system{event['system']}"] = float(event["time"])
        elif event.get("kind") == "md_registered":
            for task_id in event.get("tasks", []):
                registration[specs[task_id]["scope"]] = float(event["time"])
    for task_id, spec in specs.items():
        registration.setdefault(spec.get("scope", ""), first)

    task_rows = []
    for item in tasks:
        dep_ready = [finish[d] for d in deps.get(item.task_id, []) if d in finish]
        ready_at = max([registration.get(specs[item.task_id].get("scope", ""), first), *dep_ready])
        used, _ = usage_at(tasks, ready_at + 1e-7)
        free = subtract(capacity, used)
        task_rows.append({
            "task_id": item.task_id,
            "kind": item.task_id.split(".")[1] if "." in item.task_id else "unknown",
            "scope": specs[item.task_id].get("scope"),
            "ready_at": ready_at,
            "started_at": item.start,
            "finished_at": item.end,
            "ready_to_start_s": item.start - ready_at,
            "resource_fit_at_ready": fits(item.resources, free),
            "resource_wait_s_estimate": item.start - ready_at if not fits(item.resources, free) else 0.0,
            "resources": item.resources,
        })

    boundaries = sorted({first, last, *[x.start for x in tasks], *[x.end for x in tasks]})
    integral = {key: 0.0 for key in KEYS}
    peak = {key: 0 for key in KEYS}
    segments = []
    for left, right in zip(boundaries, boundaries[1:]):
        if right <= left:
            continue
        used, active = usage_at(tasks, (left + right) / 2)
        dt = right - left
        for key in KEYS:
            integral[key] += used[key] * dt
            peak[key] = max(peak[key], used[key])
        segments.append({"start": left, "end": right, "duration_s": dt, "used": used, "active": active})

    # The FIFO lifecycle snapshot is written after admissions, so it is not a
    # sufficient ready-queue observation by itself. Reconstruct task states at
    # every event boundary from registration, start, finish and SQLite deps.
    registration_by_task = {task_id: first for task_id in specs}
    for event in adapter:
        if event.get("kind") == "md_registered":
            for task_id in event.get("tasks", []):
                registration_by_task[task_id] = float(event["time"])
        elif event.get("kind") == "fp_registered":
            for task_id in event.get("tasks", []):
                registration_by_task[task_id] = float(event["time"])
    start_by_task = {x.task_id: x.start for x in tasks}
    end_by_task = {x.task_id: x.end for x in tasks}
    boundaries = sorted({first, last, *registration_by_task.values(), *start_by_task.values(), *end_by_task.values()})

    def state_at(time):
        ready, active = [], []
        for task_id in specs:
            if registration_by_task.get(task_id, last + 1) > time:
                continue
            start = start_by_task.get(task_id)
            end = end_by_task.get(task_id)
            if start is None or start > time:
                if all(end_by_task.get(dep, last + 1) <= time for dep in deps.get(task_id, [])):
                    ready.append(task_id)
            elif end is None or end > time:
                active.append(task_id)
        return ready, active

    snapshots = []
    for epoch in epochs:
        if epoch.get("kind") != "scheduling_epoch":
            continue
        time = float(epoch["time"])
        ready, active = state_at(time)
        used, _ = usage_at(tasks, time)
        free = subtract(capacity, used)
        immediate = [task for task in ready if task in request and fits(request[task], free)]
        blocked = [task for task in ready if task in request and task not in immediate]
        snapshots.append({"epoch": epoch.get("epoch"), "time": time, "ready_count": len(ready), "ready_tasks": ready, "active_tasks": active, "free": free, "immediately_launchable": immediate, "resource_blocked": blocked})
    dag_idle = resource_idle = launchable_window = 0.0
    zero = {key: 0 for key in KEYS}
    for left, right in zip(boundaries, boundaries[1:]):
        if right <= left:
            continue
        midpoint = (left + right) / 2
        ready, _active = state_at(midpoint)
        used, _ = usage_at(tasks, midpoint)
        free = subtract(capacity, used)
        immediate = [task for task in ready if task in request and fits(request[task], free)]
        dt = right - left
        if not ready and free != zero:
            dag_idle += dt
        elif ready and not immediate:
            resource_idle += dt
        elif immediate:
            launchable_window += dt

    result = {
        "case": str(args.case), "capacity": capacity, "wall_s": wall,
        "task_count": len(tasks), "task_counts": dict(Counter(x["kind"] for x in task_rows)),
        "peak_reserved": peak,
        "reserved_fraction_time_weighted": {key: integral[key] / (capacity[key] * wall) for key in KEYS},
        "resource_integral": integral,
        "task_work_seconds": {key: sum(x["resources"][key] * (x["finished_at"] - x["started_at"]) for x in task_rows) for key in KEYS},
        "ready_snapshot_count": len(snapshots),
        "max_ready_count": max((x["ready_count"] for x in snapshots), default=0),
        "max_immediately_launchable": max((len(x["immediately_launchable"]) for x in snapshots), default=0),
        "max_resource_blocked": max((len(x["resource_blocked"]) for x in snapshots), default=0),
        "snapshot_category_seconds": {"dag_limited_idle_conservative": dag_idle, "resource_limited_ready_conservative": resource_idle, "immediately_launchable_window": launchable_window},
        "task_records": task_rows,
        "future_scopes": [{"id": x[0], "depends_on": json.loads(x[1]), "state": x[2], "expected_kind": x[3], "version": x[4]} for x in futures],
        "graph_version_final": final_version,
        "gpu_monitor": gpu_summary(args.gpu_timeseries),
        "limitations": ["P4 FIFO did not persist explicit selected/skipped/reason fields; ready sets are reconstructed.", "CPU/DCU/memory values are scheduler reservations, not hardware counters.", "The HCU monitor is reported separately and may be unavailable on the vendor stack."],
    }
    (args.output / "resource_audit.json").write_text(json.dumps(result, indent=2, sort_keys=True))
    with (args.output / "task_delays.csv").open("w", newline="") as f:
        fields = ["task_id", "kind", "scope", "ready_at", "started_at", "finished_at", "ready_to_start_s", "resource_fit_at_ready", "resource_wait_s_estimate"]
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
        for row in task_rows: writer.writerow({key: row[key] for key in fields})
    with (args.output / "occupancy_segments.jsonl").open("w") as f:
        for row in segments: f.write(json.dumps(row, sort_keys=True) + "\n")
    report = ["# P4 Resource Utilization & Scheduling Opportunity Audit", "", f"Case: `{args.case}`", "", f"Allocation: **{args.cpus} CPU / {args.memory_mib} MiB / {args.dcus} DCU**; task wall span: **{wall:.3f} s**.", "", "| Resource | Peak reserved | Time-weighted reservation |", "|---|---:|---:|"]
    for key in KEYS: report.append(f"| {key} | {peak[key]} | {result['reserved_fraction_time_weighted'][key] * 100:.2f}% |")
    report += ["", f"Task counts: `{result['task_counts']}`.", f"Maximum reconstructed Ready count: **{result['max_ready_count']}**; immediately launchable: **{result['max_immediately_launchable']}**; resource blocked: **{result['max_resource_blocked']}**.", "", "## Conservative categories", "", f"DAG-limited idle: **{dag_idle:.3f} s**.", f"Ready but resource-limited: **{resource_idle:.3f} s**.", f"Window with an immediately launchable task: **{launchable_window:.3f} s**.", "", "P4 FIFO did not persist selected/skipped decisions. These values are reconstructed from lifecycle intervals, graph snapshots, and SQLite dependency lists.", "", f"GPU diagnostic: `{json.dumps(result['gpu_monitor'], sort_keys=True)}`. Slurm DCU reservation is not hardware utilization."]
    (args.output / "RESOURCE_UTILIZATION_AUDIT.md").write_text("\n".join(report) + "\n")
    print(json.dumps({key: result[key] for key in ("wall_s", "task_counts", "reserved_fraction_time_weighted", "max_ready_count", "max_immediately_launchable", "max_resource_blocked", "snapshot_category_seconds", "gpu_monitor")}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
