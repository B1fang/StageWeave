#!/usr/bin/env python3
"""P5-D: real two-node heterogeneous-fragment LAMMPS MPI Task."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

from taskbridge.core import DependencyManager, TaskSpec
from taskbridge.multinode import (AllocationResources, MultiNodeSlurmRuntime,
                                  NodeAwareScheduler, NodeResourceManager,
                                  PlacementRequest)
from taskbridge.slurm import Resources


LMP = Path('/public/home/scnethpc26111/lammps-bw-20261015/build/lmp')


def write_input(case: Path):
    (case / 'task' / 'in.lammps').write_text('''
clear
units lj
dimension 3
boundary p p p
atom_style atomic
lattice sc 0.8
region box block 0 4 0 4 0 4
create_box 1 box
create_atoms 1 box
mass 1 1.0
velocity all create 1.0 87287 mom yes rot no
pair_style lj/cut 2.5
pair_coeff * * 1.0 1.0 2.5
neighbor 0.3 bin
neigh_modify delay 0 every 1 check yes
thermo 10
thermo_style custom step atoms temp pe etotal
fix int all nve
run 20
write_data data.final
'''.lstrip())


def validate(task):
    work = Path(task.cwd)
    log = work / 'p5d.log'
    result = work / 'data.final'
    return log.is_file() and 'Loop time of' in log.read_text(errors='ignore') and result.is_file()


def main():
    case = Path(os.environ['P5_CASE']).resolve()
    case.mkdir(parents=True, exist_ok=True)
    write_input(case)
    allocation = AllocationResources.from_environment()
    (case / 'allocation_resources.json').write_text(json.dumps(allocation.as_dict(), indent=2, sort_keys=True))
    if len(allocation.nodes) != 2:
        raise RuntimeError(f'P5-D requires two allocated nodes, got {len(allocation.nodes)}')
    # The allocation carries the partition-required one DCU per node; the
    # actual CPU MPI Step below requests zero DCU.  This distinction is part of
    # the recorded resource contract.

    manager = DependencyManager(case / 'manager.sqlite')
    task_dir = case / 'task'
    # Occupy half of each node with two real Job Steps.  The distributed Task
    # below then needs the sum of the two fragmented free portions; no single
    # node can satisfy its total request.
    runtime = MultiNodeSlurmRuntime(case / 'runtime', os.environ['SLURM_JOB_ID'])
    ledger = NodeResourceManager(allocation)
    occupiers = []
    for index, node in enumerate((allocation.nodes[0].name, allocation.nodes[1].name)):
        occupier = TaskSpec(f'p5d.occupier.{index}', 'p5d.occupiers', 'sleep 20',
                            str(task_dir), f'occupier{index}.out', f'occupier{index}.err',
                            {},
                            nodes=1, ranks_per_node=1, cpus_per_rank=2,
                            memory_per_node_mib=(4096 if index == 0 else 12288), dcus_per_node=0)
        placement = ledger.reserve_fixed(
            occupier.id, {node: Resources(2 if index == 0 else 4, 4096 if index == 0 else 12288, 0)},
            PlacementRequest(1, Resources(2 if index == 0 else 4, 4096 if index == 0 else 12288, 0),
                             ranks_per_node=1, cpus_per_rank=2))
        handle = runtime.launch(occupier, 1, placement)
        occupiers.append((occupier, handle, placement))

    task = TaskSpec(
        'p5d.hetero.lammps', 'p5d.hetero',
        f'printf "%s\\n" "$LD_LIBRARY_PATH" > p5d.env; '
        f'ldd {LMP} > p5d.ldd 2>&1; '
        f'{LMP} -in in.lammps -log p5d.log',
        str(task_dir), 'p5d.stdout', 'p5d.stderr', {},
        nodes=2, ranks_per_node=1, cpus_per_rank=2,
        memory_per_node_mib=0, dcus_per_node=0, launcher='mpi',
        distributed=True, total_cpus=10, total_memory_mib=16384, total_dcus=2)
    manager.submit_task(task)
    manager.seal_scope(task.scope)
    scheduler = NodeAwareScheduler(manager, runtime, ledger,
                                   lambda _: None, validate, case / 'lifecycle.jsonl')
    scheduler.tick()
    if list(scheduler.active) != [task.id]:
        raise RuntimeError('P5-D Task was not launched')
    aggregate_placement = scheduler.active[task.id]['manifest']['placement']
    if len(aggregate_placement['nodes']) != 2 or len({tuple(x.values()) for x in aggregate_placement['resources_by_node'].values()}) == 1:
        raise RuntimeError(f'non-gang placement: {aggregate_placement}')
    while scheduler.active:
        time.sleep(.2)
        scheduler.tick()
    # The occupiers are real Steps and must be collected before the allocation
    # can pass the zero-reservation check.
    for occupier, handle, occupier_placement in occupiers:
        while True:
            result = runtime.collect(handle, lambda _: True)
            if result is not None:
                if result != (0, True):
                    raise RuntimeError(f'occupier failed: {occupier.id}')
                ledger.release(occupier.id)
                break
            time.sleep(.2)
    state = manager.db.execute('SELECT state FROM tasks WHERE id=?', (task.id,)).fetchone()
    if state != ('succeeded',):
        raise RuntimeError(f'Task state is {state}')
    if any(x.cpus or x.memory_mib or x.dcus for x in ledger.reserved.values()):
        raise RuntimeError(f'ledger not released: {ledger.snapshot()}')
    (case / 'p5d_hetero_result.json').write_text(json.dumps({
        'passed': True, 'allocation_id': allocation.allocation_id,
        'nodes': [n.name for n in allocation.nodes],
        'placement': aggregate_placement,
        'task_state': state[0], 'ledger': ledger.snapshot(),
    }, indent=2, sort_keys=True))
    manager.db.close()


if __name__ == '__main__':
    main()
