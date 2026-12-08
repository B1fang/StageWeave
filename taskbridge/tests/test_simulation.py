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


class RateSimulationTests(unittest.TestCase):
    """Processor-sharing semantics of RateSimRuntime."""

    def run_rate(self, tasks, node_cpus, slowdown):
        from taskbridge.simulation import RateSimRuntime
        with tempfile.TemporaryDirectory() as td:
            clock = VirtualClock(0.0)
            manager = DependencyManager(Path(td) / 'm.sqlite')
            for t in tasks:
                manager.submit_task(t)
            manager.seal_scope('s')
            ledger = NodeLedger([NodeCapacity(f'n{i}', Resources(c, 0, 0)) for i, c in enumerate(node_cpus)], request)
            runtime = RateSimRuntime(clock, lambda t, p: t.attrs['seconds'], slowdown)
            sched = Scheduler(manager, runtime, ledger, make_policy('fifo'), lambda t: True,
                              Path(td) / 'j.jsonl', clock=clock)
            for _ in range(100):
                sched.tick()
                if all(r['state'] == 'succeeded' for r in manager.task_rows()) and not sched.active:
                    break
                self.assertTrue(runtime.advance())
            manager.db.close()
            return clock(), {r['task_id']: r for r in runtime.records}

    def test_no_slowdown_matches_fixed_durations(self):
        end, rec = self.run_rate([task('a', 's', 10, 1), task('b', 's', 30, 1)], [2], None)
        self.assertEqual(end, 30)

    def test_co_located_tasks_share_until_one_finishes(self):
        # Both slowed 2x while together: a (10 s of work) ends at 20; b then has
        # 30-10=20 s left alone and ends at 40.
        same_node = lambda t, p, others: 1.0 + sum(
            1 for _, q in others if set(q.resources_by_node) & set(p.resources_by_node))
        end, rec = self.run_rate([task('a', 's', 10, 1), task('b', 's', 30, 1)], [2], same_node)
        self.assertAlmostEqual(rec['a']['end'], 20)
        self.assertAlmostEqual(end, 40)
        self.assertAlmostEqual(rec['b']['max_slowdown'], 2.0)
        # On two nodes they do not interfere.
        end, _ = self.run_rate([task('a', 's', 10, 1), task('b', 's', 30, 1)], [1, 1], same_node)
        self.assertAlmostEqual(end, 30)


class PlacementStrategyTests(unittest.TestCase):
    def nodes(self, placement):
        from taskbridge.scheduling import NodeResourceManager
        m = NodeResourceManager([NodeCapacity('n0', Resources(16, 0, 0)), NodeCapacity('n1', Resources(16, 0, 0))],
                                placement)
        from taskbridge.model import PlacementRequest
        m.place('busy', PlacementRequest(1, Resources(8, 0, 0)))      # n0 half full (best fit)
        return m, PlacementRequest

    def test_best_fit_packs_spread_balances(self):
        m, PR = self.nodes('best_fit')
        self.assertEqual(m.place('t', PR(1, Resources(4, 0, 0))).nodes, ('n0',))
        m, PR = self.nodes('spread')
        self.assertEqual(m.place('t', PR(1, Resources(4, 0, 0))).nodes, ('n1',))

    def test_custom_strategy_sees_task_and_running(self):
        from taskbridge.scheduling import NodeLedger, register_placement
        seen = {}

        @register_placement('test_last_node')
        def last(candidates, ctx):
            seen.update(task=ctx.task.id if ctx.task else None, running=sorted(ctx.running))
            return max(candidates, key=lambda c: ctx.order.index(c[0][-1]))
        ledger = NodeLedger([NodeCapacity('n0', Resources(4, 0, 0)), NodeCapacity('n1', Resources(4, 0, 0))],
                            request, placement='test_last_node')
        self.assertEqual(ledger.reserve(task('x', 's', 1, 2)).runtime_arg.nodes, ('n1',))
        self.assertEqual(seen, {'task': 'x', 'running': []})

    def test_unknown_strategy_is_rejected(self):
        from taskbridge.scheduling import NodeResourceManager
        with self.assertRaises(ValueError):
            NodeResourceManager([NodeCapacity('n0', Resources(1, 0, 0))], 'no_such')


if __name__ == '__main__':
    unittest.main()
