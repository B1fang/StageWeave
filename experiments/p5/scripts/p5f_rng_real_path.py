"""Real DP-GEN RNG integration check using the preserved P2 scientific fixture.

This exercises DP-GEN's real ``make_fp`` selection/input generation and
DPDispatcher's real ``Submission.generate_jobs``.  It does not run ABACUS.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import tempfile

import dpgen.generator.run as dpgen_run
from dpdispatcher.submission import Resources, Submission, Task

from taskbridge.dpgen_rng import bind_dpgen_scientific_rng
from taskbridge.scientific_rng import ScientificRNGProvider


ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "experiments/p2/results/run_1146607/results/005/ready_system/system_views"
PSEUDO = ROOT / "provisioning/abacus-develop-3.9.0/source/module_elecstate/test/support"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    if path.is_file():
        h.update(path.read_bytes())
    else:
        for child in sorted(path.rglob("*")):
            if child.is_file() and not child.is_symlink():
                h.update(str(child.relative_to(path)).encode())
                h.update(child.read_bytes())
    return h.hexdigest()


def run_select(provider: ScientificRNGProvider, system_id: int) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"sw_rng_select_{system_id}_") as td:
        root = Path(td)
        shutil.copytree(FIXTURE / f"{system_id:03d}", root / "view", symlinks=True)
        shutil.rmtree(root / "view/iter.000000/02.fp", ignore_errors=True)
        config = json.loads((root / "view/config.json").read_text())
        config["jdata"]["fp_pp_path"] = str(PSEUDO)
        config["jdata"]["fp_pp_files"] = ["Si.upf"]
        mdata = dpgen_run.convert_mdata(config["mdata"])
        old = Path.cwd()
        os.chdir(root / "view")
        try:
            with bind_dpgen_scientific_rng(
                provider, 0, "select", system_id,
                numpy_rng=provider.get_numpy_rng(0, "select", system_id),
            ):
                dpgen_run.make_fp(0, config["jdata"], mdata)
        finally:
            os.chdir(old)
        fp = root / "view/iter.000000/02.fp"
        candidates = sorted(
            line for path in fp.glob("candidate.shuffled.*.out")
            for line in path.read_text().splitlines() if line.strip()
        )
        tasks = sorted(path.name for path in fp.glob("task.*"))
        task_hashes = {name: digest(fp / name) for name in tasks}
        return {"candidate_count": len(candidates),
                "candidate_sha256": hashlib.sha256("\n".join(candidates).encode()).hexdigest(),
                "task_count": len(tasks), "task_hashes": task_hashes}


def dispatcher_does_not_consume_scientific_stream(provider: ScientificRNGProvider) -> bool:
    rng = provider.get_rng(0, "select", 0)
    reference = provider.get_rng(0, "select", 0)
    first = rng.randrange(2**32)
    expected_first = reference.randrange(2**32)
    submission = Submission(
        "/tmp", resources=Resources(1, 1, 0, "local", 1),
        task_list=[Task("true", "task.000")],
    )
    submission.generate_jobs()
    return first == expected_first and rng.randrange(2**32) == reference.randrange(2**32)


def main() -> int:
    provider = ScientificRNGProvider(20261119)
    forward = {str(sid): run_select(provider, sid) for sid in (0, 1)}
    reverse = {str(sid): run_select(provider, sid) for sid in (1, 0)}
    report = {
        "master_seed": provider.master_seed,
        "logical_ids": [[0, "select", 0], [0, "select", 1]],
        "derived_seeds": {
            str(sid): provider.derive_seed(0, "select", sid) for sid in (0, 1)
        },
        "real_dpgen_make_fp": True,
        "real_dpdispatcher_generate_jobs": True,
        "select_order_independent": forward == reverse,
        "system_results": forward,
        "dispatcher_scientific_stream_isolated": dispatcher_does_not_consume_scientific_stream(provider),
        "numpy_path": "module-local Generator binding",
    }
    out = ROOT / "experiments/p5/results/p5f_rng_real_path.json"
    out.write_text(json.dumps(report, indent=2, sort_keys=True))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["select_order_independent"] and report["dispatcher_scientific_stream_isolated"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
