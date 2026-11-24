"""P5-F real DP-GEN MD Task ON/OFF rank-relayout acceptance."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
from dataclasses import replace

from taskbridge.core import TaskSpec
from taskbridge.dpgen import set_rank_relayout
from taskbridge.execution import normalize_task_fields
from taskbridge.multinode import (AllocationResources, MultiNodeSlurmRuntime,
                                  NodeResourceManager, Placement,
                                  PlacementRequest, task_request)
from taskbridge.slurm import Resources

ROOT = Path(os.environ['SW_ROOT_P5']).resolve()
CASE = Path(os.environ['SW_CASE']).resolve()
SOURCE = Path(os.environ['SW_DPGEN_CAPTURE']).resolve()
TASK_EXEC = ROOT / 'scripts' / 'task_exec_p5.sh'
RANK_PAYLOAD = ROOT / 'scripts' / 'p5f_rank_payload.sh'
EXPECTED_NODES = []


def normalized_dpgen_task():
    raw = TaskSpec(**json.loads(SOURCE.read_text())[0])
    gpu_exec = Path(os.environ['SW_GPU_STAGE']).resolve() / 'gpu_container_exec.sh'
    command = ('srun -N2 -n4 -c2 --mpi=pmix '
               f'bash {RANK_PAYLOAD}')
    resources = {'number_node': 2, 'cpu_per_node': 8, 'gpu_per_node': 1,
                 'group_size': 1, 'para_deg': 1, 'memory_size': 20}
    analysis, normalized = normalize_task_fields(command, resources)
    if analysis.status != 'resolved':
        raise RuntimeError(analysis.reason)
    execution = normalized.pop('execution')
    # This task is reconstructed from the persisted native DP-GEN capture.
    # Reapply the same adapter provenance that capture_tasks() adds when the
    # record is created; the persisted P5-E artifact predates that field.
    execution['rank_relayout_supported'] = bool(analysis.distributed)
    execution['rank_relayout_enabled'] = False
    execution['baseline_layout'] = {
        'nodes': analysis.nodes,
        'ranks_per_node': analysis.ranks_per_node,
        'total_ranks': analysis.total_ranks,
        'cpus_per_rank': analysis.cpus_per_rank,
    }
    execution['source_dpgen_command'] = raw.command
    contract = dict(raw.contract)
    contract.update(resources=resources, execution=execution,
                    work_base=str(Path(raw.cwd).parent),
                    backward_files=list(raw.contract.get('backward_files', [])) + ['rank_*.txt'])
    return replace(raw, id='p5f.dpgen.md.task.000.000000', command=command,
                   contract=contract, **normalized)


def valid(task):
    work = Path(task.cwd)
    if not (work / 'model_devi.out').is_file():
        return False
    records = {}
    for path in sorted(work.glob('rank_*.txt')):
        fields = dict(item.split('=', 1) for item in path.read_text().split())
        records[int(fields['rank'])] = fields['host']
    if set(records) != {0, 1, 2, 3}:
        return False
    if set(records.values()) != set(EXPECTED_NODES):
        return False
    counts = {node: sum(host == node for host in records.values())
              for node in EXPECTED_NODES}
    (work / 'rank_mapping.json').write_text(json.dumps(records, indent=2, sort_keys=True))
    (work / 'rank_counts.json').write_text(json.dumps(counts, indent=2, sort_keys=True))
    return sorted(counts.values()) == [1, 3]


def launch_occupiers(runtime, ledger, case, nodes, generation):
    handles = []
    placements = []
    for index, (node, cpus) in enumerate(zip(nodes, (6, 2))):
        occ = TaskSpec(f'p5f.occupier.{generation}.{index}', 'occupiers', 'sleep 30',
                       str(case), f'occ{index}.out', f'occ{index}.err',
                       {'forward_files': [], 'backward_files': [],
                        'work_base': str(case)})
        placement = Placement(occ.id, (node,),
                              PlacementRequest(1, Resources(cpus, 1, 1),
                                               ranks_per_node=1,
                                               cpus_per_rank=cpus,
                                               launcher='shell'),
                              {node: Resources(cpus, 1, 1)})
        ledger.reserve_fixed(occ.id, placement.resources_by_node)
        handles.append(runtime.launch(occ, 1, placement))
        placements.append((occ, placement))
    return handles, placements


def stop_occupiers(ledger, handles, placements):
    for handle in handles:
        handle['process'].terminate()
    for handle in handles:
        handle['process'].wait(timeout=40)
        handle['log'].close()
    for occ, _ in placements:
        ledger.release(occ.id)


def main():
    CASE.mkdir(parents=True, exist_ok=True)
    allocation = AllocationResources.from_environment()
    if len(allocation.nodes) != 2:
        raise RuntimeError(f'need exactly 2 nodes: {allocation.as_dict()}')
    runtime = MultiNodeSlurmRuntime(CASE / 'runtime', os.environ['SLURM_JOB_ID'])
    ledger = NodeResourceManager(allocation)
    nodes = [n.name for n in allocation.nodes]
    EXPECTED_NODES[:] = nodes
    task = normalized_dpgen_task()
    # Keep the captured DP-GEN memory budget as the governing scale while
    # leaving 1 MiB per node for each CPU-only occupier.  The resulting free
    # memory is 20479 MiB/node, so CPU (not memory) is the sole fragmentation
    # constraint and the ON split remains physically admissible.
    task = replace(task, memory_per_node_mib=20479)

    handles, placements = launch_occupiers(runtime, ledger, CASE, nodes, 0)
    off = task_request(task, lambda _: Resources(8, 20480, 1))
    off_placement = ledger.place('p5f.off', off)
    if off_placement is not None:
        raise AssertionError('relayout OFF admitted fragmented task')
    (CASE / 'off.json').write_text(json.dumps({
        'supported': task.contract['execution']['rank_relayout_supported'],
        'enabled': task.contract['execution']['rank_relayout_enabled'],
        'admitted': False, 'free': ledger.free()}, default=str, indent=2))
    stop_occupiers(ledger, handles, placements)

    handles, placements = launch_occupiers(runtime, ledger, CASE, nodes, 1)
    on_task = set_rank_relayout(task, True)
    on = task_request(on_task, lambda _: Resources(8, 20480, 1))
    placement = ledger.place(on_task.id, on)
    if (placement is None or placement.resources_by_node[nodes[0]].cpus != 2 or
            placement.resources_by_node[nodes[1]].cpus != 6):
        raise AssertionError(f'ON did not choose 1+3: {placement.as_dict() if placement else None}')
    handle = runtime.launch(on_task, 1, placement)
    while handle['process'].poll() is None:
        time.sleep(.5)
    result = runtime.collect(handle, valid)
    if result != (0, True):
        raise RuntimeError(f'ON task failed: {result}')
    ledger.release(on_task.id)
    stop_occupiers(ledger, handles, placements)
    output = {'passed': True, 'off_admitted': False, 'on_result': result,
              'placement': placement.as_dict(), 'ledger_final': ledger.snapshot()}
    (CASE / 'result.json').write_text(json.dumps(output, indent=2))
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
