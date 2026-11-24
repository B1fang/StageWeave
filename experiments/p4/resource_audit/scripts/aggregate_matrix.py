#!/usr/bin/env python3
"""Aggregate only scientifically validated P4 resource runs."""
import csv, json, re, sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
out = Path(sys.argv[2] if len(sys.argv) > 2 else root / "matrix_summary.csv")
rows, excluded = [], []
pat = re.compile(r"resource_(?P<job>\d+)_(?P<strategy>fifo|joint)_(?P<dcus>\d+)_r(?P<repeat>\d+)$")
base = root / "results" if (root / "results").is_dir() else root
for d in sorted(base.glob("resource_*")):
    if not d.is_dir():
        continue
    m = pat.match(d.name)
    if not m:
        continue
    status = (d / "postprocess_status").read_text().strip() if (d / "postprocess_status").is_file() else "missing"
    metrics_path = d / "P4_1170724_METRICS.json"
    if status != "PASS" or not metrics_path.is_file():
        excluded.append((d.name, status))
        continue
    try:
        x = json.loads(metrics_path.read_text())
        n, s = x["native"], x["stageweave"]
        # The DP-GEN FP machine template always records gpu_per_node=0 in
        # this P4 workload, so classify the scenario from the actual ABACUS
        # backend marker emitted by the completed task logs.
        markers = []
        for log in d.glob("stageweave/runtime/**/output.log"):
            try:
                text = log.read_text(errors="ignore")
            except OSError:
                continue
            if "RUNNING WITH DEVICE  : CPU" in text:
                markers.append("cpu")
            if "RUNNING WITH DEVICE  : GPU" in text:
                markers.append("gpu")
        hetero = "cpu" in markers
        rows.append({
            "job": int(m["job"]), "strategy": m["strategy"], "dcus": int(m["dcus"]),
            "repeat": int(m["repeat"]), "heterogeneous_cpu_fp": hetero,
            "native_makespan_s": n["makespan_s"], "stageweave_makespan_s": s["makespan_s"],
            "delta_s": s["makespan_s"] - n["makespan_s"],
            "stageweave_train_s": s["task_groups"]["train"]["critical_span_s"],
            "stageweave_md_s": s["task_groups"]["md"]["critical_span_s"],
            "stageweave_fp_s": s["task_groups"]["fp"]["critical_span_s"],
            "md_fp_overlap_s": s["md_fp_overlap_s"],
            "control_overhead_s": s["control_overhead_sum_s"],
            "idle_outside_task_union_s": s["idle_outside_task_union_s"],
        })
    except Exception as e:
        excluded.append((d.name, "parse_error:" + repr(e)))

fields = list(rows[0]) if rows else ["job", "strategy", "dcus", "repeat"]
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
summary = out.with_suffix(".md")
with summary.open("w") as f:
    f.write("# Validated resource matrix\n\n")
    f.write(f"Validated runs: **{len(rows)}**; excluded/incomplete: **{len(excluded)}**.\n\n")
    if rows:
        f.write("| strategy | DCU | hetero CPU FP | n | native s | StageWeave s | delta s | overlap s |\n")
        f.write("|---|---:|:---:|---:|---:|---:|---:|---:|\n")
        for strat in ("fifo", "joint"):
            for dcus in sorted({r["dcus"] for r in rows}):
                for het in (False, True):
                    q=[r for r in rows if r["strategy"]==strat and r["dcus"]==dcus and r["heterogeneous_cpu_fp"]==het]
                    if not q: continue
                    avg=lambda k: sum(r[k] for r in q)/len(q)
                    f.write(f"| {strat} | {dcus} | {str(het).lower()} | {len(q)} | {avg('native_makespan_s'):.2f} | {avg('stageweave_makespan_s'):.2f} | {avg('delta_s'):.2f} | {avg('md_fp_overlap_s'):.2f} |\n")
    if excluded:
        f.write("\n## Excluded runs\n\n")
        for name, reason in excluded: f.write(f"- `{name}`: {reason}\n")
print(json.dumps({"validated": len(rows), "excluded": len(excluded), "csv": str(out), "markdown": str(summary)}, indent=2))
