"""The real engine on a virtual clock gives analytically known schedules."""
import json
import tempfile
import unittest
from pathlib import Path

from taskbridge.model import NodeCapacity, Resources, TaskSpec
from taskbridge.scheduling import NodeLedger, Scheduler, make_policy
from taskbridge.simulation import SimRuntime, VirtualClock
from taskbridge.state import DependencyManager


def task(tid, scope, seconds, cpus):
    return TaskSpec(tid, scope, 'true', '/tmp', 'o', 'e', {},
                    attrs={'kind': 'k', 'work': seconds, 'cpus': cpus, 'dcus': 0, 'seconds': seconds})


def request(t):
    return Resources(t.attrs['cpus'], 0, 0)


def run(tasks, node_cpus, policy='fifo'):
    with tempfile.TemporaryDirectory() as td:
        clock = VirtualClock(1000.0)
        manager = DependencyManager(Path(td) / 'm.sqlite')
        for t in tasks:
            manager.submit_task(t)
        for scope in {t.scope for t in tasks}:
            manager.seal_scope(scope)
        ledger = NodeLedger([NodeCapacity(f'n{i}', Resources(c, 0, 0)) for i, c in enumerate(node_cpus)], request)
        runtime = SimRuntime(clock, lambda t, placement: t.attrs['seconds'])
        sched = Scheduler(manager, runtime, ledger, make_policy(policy), lambda t: True,
                          Path(td) / 'j.jsonl', clock=clock)
        for _ in range(100):
            sched.tick()
            if all(r['state'] == 'succeeded' for r in manager.task_rows()) and not sched.active:
                break
            if not runtime.advance():
                raise AssertionError('deadlock: nothing running and work remains')
        times = [json.loads(l)['time'] for l in (Path(td) / 'j.jsonl').read_text().splitlines()]
        manager.db.close()
        return clock() - 1000.0, runtime.records, times


class SimulationTests(unittest.TestCase):
    def test_serial_and_parallel_makespans(self):
        tasks = [task('a', 's', 10, 2), task('b', 's', 30, 2)]
        self.assertEqual(run(tasks, [2])[0], 40)      # one slot: serial
        self.assertEqual(run(tasks, [2, 2])[0], 30)   # two nodes: parallel

    def test_policy_order_changes_virtual_makespan(self):
        # 1 short + 1 long that fit together only one at a time, then a 2-CPU filler.
        tasks = [task('short', 's', 10, 4), task('long', 's', 50, 4), task('fill', 's', 40, 2)]
        fifo, _, _ = run(tasks, [6])
        self.assertEqual(fifo, 60)                    # short+fill, then long
        records = run(tasks, [6])[1]
        self.assertEqual([r['task_id'] for r in sorted(records, key=lambda r: r['start'])][:2], ['short', 'fill'])

    def test_engine_time_is_virtual(self):
        _, _, times = run([task('a', 's', 5, 1)], [1])
        self.assertTrue(times and all(1000.0 <= t <= 1005.0 for t in times))


class RelayoutNodeCountTests(unittest.TestCase):
    """A single-node MPI launcher (``srun -n 8``, nodes=1) may span nodes only
    when its relayout is ``free`` (P6 had it pinned to one node)."""

    def fp(self, relayout):
        return TaskSpec('fp', 's', 'true', '/tmp', 'o', 'e', {}, nodes=1, ranks_per_node=8,
                        cpus_per_rank=1, memory_per_node_mib=8192, launcher='srun', distributed=True,
                        execution_mode='mpi', placement_policy='remap', total_ranks=8, relayout=relayout)

    def test_free_spans_nodes_fixed_does_not(self):
        from taskbridge.scheduling import NodeResourceManager, task_request
        for relayout, expect in (('fixed', None), ('free', {'n0': 4, 'n1': 4})):
            nodes = NodeResourceManager([NodeCapacity('n0', Resources(4, 8192, 0)),
                                         NodeCapacity('n1', Resources(4, 8192, 0))])
            placement = nodes.place('fp', task_request(self.fp(relayout), None))
            got = None if placement is None else {n: r.cpus for n, r in placement.resources_by_node.items()}
            self.assertEqual(got, expect, relayout)

    def test_free_prefers_one_node_when_it_fits(self):
        from taskbridge.scheduling import NodeResourceManager, task_request
        nodes = NodeResourceManager([NodeCapacity('n0', Resources(8, 8192, 0)),
                                     NodeCapacity('n1', Resources(8, 8192, 0))])
        placement = nodes.place('fp', task_request(self.fp('free'), None))
        self.assertEqual(len(placement.nodes), 1)


if __name__ == '__main__':
    unittest.main()
