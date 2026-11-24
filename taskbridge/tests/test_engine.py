"""Pluggability and application-decoupling acceptance for the engine.

The workflow here is deliberately *not* DP-GEN: a generic three-stage DAG
(prep -> 3 parallel sims per branch -> post per branch) with application
hints only in ``TaskSpec.attrs``.  Every registered policy must complete it
over both ledgers with the same engine.
"""
import ast
import json
import tempfile
import unittest
from pathlib import Path

from taskbridge.core import DependencyManager, TaskSpec
from taskbridge.dynamic import DynamicGraph
from taskbridge.engine import Scheduler
from taskbridge.ledger import NodeLedger, PoolLedger
from taskbridge.multinode import NodeCapacity
from taskbridge.policy import (DAGPriorityPolicy, Plan, Policy, available_policies,
                               make_policy, register_policy)
from taskbridge.resources import Resources
from taskbridge.strategy import ETAPredictor


class FakeRuntime:
    """Completes every Task on the tick after its launch."""

    def __init__(self, fail_once=()):
        self.launched = []
        self.fail_once = set(fail_once)

    def launch(self, task, attempt, arg):
        self.launched.append((task.id, attempt, arg))
        return {'task': task, 'attempt': attempt, 'arg': arg, 'polls': 0}

    def collect(self, handle, validate):
        handle['polls'] += 1
        if handle['polls'] < 2:
            return None
        if handle['task'].id in self.fail_once:
            self.fail_once.discard(handle['task'].id)
            return 1, False
        return 0, bool(validate(handle['task']))


def task(tid, scope, kind, work, cpus, dcus):
    return TaskSpec(tid, scope, 'true', '/tmp', 'o', 'e', {},
                    attrs={'kind': kind, 'work': work, 'cpus': cpus, 'dcus': dcus})


def request(t):
    return Resources(t.attrs['cpus'], 1024 * t.attrs['cpus'], t.attrs['dcus'])


def build_workflow(manager, graph):
    manager.submit_task(task('prep', 'prep', 'prep', 1, 2, 0))
    manager.seal_scope('prep')
    for b in range(2):
        graph.declare_future_scope(f'sim.b{b}', ['prep'], 'sim')
        graph.declare_future_scope(f'post.b{b}', [f'sim.b{b}'], 'post')


def drive(scheduler, manager, graph, limit=200):
    """Adapter loop: expand future scopes when their dependencies complete."""
    for _ in range(limit):
        scheduler.tick()
        graph.refresh()
        done = {s for _, k, s in manager.events_after() if k in ('scope_completed', 'future_scope_completed')}
        for b in range(2):
            if 'prep' in done:
                sims = [task(f's{b}.{i}', f'sim.b{b}', 'sim', 10 * (i + 1) * (b + 1), 2, 1) for i in range(3)]
                graph.expand_scope(f'sim.b{b}', sims)
                if graph.db.execute('SELECT state FROM future_scopes WHERE id=?', (f'sim.b{b}',)).fetchone()[0] == 'expanded':
                    graph.seal_scope(f'sim.b{b}')
            if f'sim.b{b}' in done:
                graph.expand_scope(f'post.b{b}', [task(f'p{b}', f'post.b{b}', 'post', 5, 4, 0)])
                if graph.db.execute('SELECT state FROM future_scopes WHERE id=?', (f'post.b{b}',)).fetchone()[0] == 'expanded':
                    graph.seal_scope(f'post.b{b}')
        rows = manager.task_rows()
        if len(rows) == 9 and all(r['state'] == 'succeeded' for r in rows) and not scheduler.active:
            return True
    return False


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def ledgers(self):
        yield 'pool', PoolLedger(Resources(8, 8192, 2), request)
        yield 'node', NodeLedger([NodeCapacity('n1', Resources(4, 4096, 1)),
                                  NodeCapacity('n2', Resources(4, 4096, 1))], request)

    def test_every_policy_runs_generic_workflow_on_every_ledger(self):
        hist = self.root / 'h.json'
        hist.write_text(json.dumps([{'kind': 'sim', 'cpus': 2, 'dcus': 1, 'work': 10, 'seconds': 10}]))
        names = available_policies()
        self.assertTrue({'fifo', 'lpt', 'dag_priority', 'joint'} <= set(names))
        for name in names:
            for lname, ledger in self.ledgers():
                with self.subTest(policy=name, ledger=lname):
                    case = self.root / f'{name}_{lname}'
                    case.mkdir()
                    m = DependencyManager(case / 'm.db')
                    g = DynamicGraph(m)
                    build_workflow(m, g)
                    s = Scheduler(m, FakeRuntime(), ledger, make_policy(name, predictor=ETAPredictor(hist)),
                                  lambda t: True, case / 'journal.jsonl', graph=g)
                    self.assertTrue(drive(s, m, g))
                    if lname == 'pool':
                        self.assertEqual(ledger.free(), ledger.capacity)
                    else:
                        self.assertEqual(ledger.free_total(), ledger.capacity)
                    kinds = [json.loads(x)['kind'] for x in (case / 'journal.jsonl').read_text().splitlines()]
                    self.assertEqual(kinds.count('task_started'), 9)
                    self.assertEqual(kinds.count('task_finished'), 9)
                    m.db.close()

    def test_lpt_orders_by_predicted_work_from_attrs(self):
        m = DependencyManager(self.root / 'm.db')
        for i, work in enumerate([10, 40, 20]):
            m.submit_task(task(f't{i}', 'x', 'sim', work, 2, 1))
        hist = self.root / 'h.json'
        hist.write_text(json.dumps([{'kind': 'sim', 'cpus': 2, 'dcus': 1, 'work': 1, 'seconds': 1}]))
        rt = FakeRuntime()
        s = Scheduler(m, rt, PoolLedger(Resources(2, 2048, 1), request),
                      make_policy('lpt', predictor=ETAPredictor(hist)), lambda t: True, self.root / 'j')
        s.tick()
        self.assertEqual([x[0] for x in rt.launched], ['t1'])

    def test_dag_priority_uses_scope_graph_not_task_ids(self):
        m = DependencyManager(self.root / 'm.db')
        g = DynamicGraph(m)
        # Two scopes; only 'a' gates a declared future scope and has one Task
        # left, so its Task must outrank the others although it was registered
        # last and has the largest ID (FIFO or ID order would both pick 'aaa').
        m.submit_task(task('aaa', 'b', 'sim', 10, 2, 1)); m.submit_task(task('aab', 'b', 'sim', 10, 2, 1)); m.seal_scope('b')
        m.submit_task(task('zzz', 'a', 'sim', 10, 2, 1)); m.seal_scope('a')
        g.declare_future_scope('after_a', ['a'], 'post')
        rt = FakeRuntime()
        s = Scheduler(m, rt, PoolLedger(Resources(2, 2048, 1), request), DAGPriorityPolicy(),
                      lambda t: True, self.root / 'j', graph=g)
        s.tick()
        self.assertEqual([x[0] for x in rt.launched], ['zzz'])

    def test_attrs_priority_hint_and_custom_policy_registration(self):
        @register_policy('test_reverse')
        class Reverse(Policy):
            name = 'test_reverse'

            def __init__(self, **_):
                super().__init__(None)

            def plan(self, ready, ctx):
                from taskbridge.policy import Choice
                return Plan([Choice(t) for t in reversed(ready)])

        m = DependencyManager(self.root / 'm.db')
        for i in range(3):
            m.submit_task(task(f't{i}', 'x', 'sim', 1, 2, 1))
        rt = FakeRuntime()
        s = Scheduler(m, rt, PoolLedger(Resources(2, 2048, 1), request), 'test_reverse',
                      lambda t: True, self.root / 'j')
        s.tick()
        self.assertEqual([x[0] for x in rt.launched], ['t2'])

    def test_retry_policy_and_failure_after_budget(self):
        m = DependencyManager(self.root / 'm.db')
        m.submit_task(task('t', 'x', 'sim', 1, 2, 0)); m.seal_scope('x')
        ledger = PoolLedger(Resources(2, 2048, 0), request)
        s = Scheduler(m, FakeRuntime(fail_once={'t'}), ledger, 'fifo', lambda t: True,
                      self.root / 'j', max_retries=1)
        for _ in range(6):
            s.tick()
        self.assertEqual(m.task_rows()[0]['state'], 'succeeded')
        self.assertEqual(m.task_attempt('t'), 2)
        m2 = DependencyManager(self.root / 'm2.db')
        m2.submit_task(task('t', 'x', 'sim', 1, 2, 0))
        s2 = Scheduler(m2, FakeRuntime(fail_once={'t'}), PoolLedger(Resources(2, 2048, 0), request),
                       'fifo', lambda t: True, self.root / 'j2')
        s2.tick(); s2.tick()
        with self.assertRaises(RuntimeError):
            s2.tick()

    def test_launch_failure_rolls_back_ledger_and_task(self):
        class Broken(FakeRuntime):
            def launch(self, task, attempt, arg):
                raise OSError('srun missing')
        m = DependencyManager(self.root / 'm.db')
        m.submit_task(task('t', 'x', 'sim', 1, 2, 1))
        ledger = PoolLedger(Resources(2, 2048, 1), request)
        s = Scheduler(m, Broken(), ledger, 'joint', lambda t: True, self.root / 'j')
        with self.assertRaises(OSError):
            s.tick()
        self.assertEqual(ledger.free(), ledger.capacity)
        self.assertEqual(m.task_rows()[0]['state'], 'failed')

    def test_packing_bounded_for_many_small_cpu_tasks(self):
        m = DependencyManager(self.root / 'm.db')
        for i in range(60):
            m.submit_task(task(f'c{i:02d}', 'x', 'fp', 1, 1, 0))
        rt = FakeRuntime()
        s = Scheduler(m, rt, PoolLedger(Resources(32, 65536, 0), request), 'joint',
                      lambda t: True, self.root / 'j')
        s.tick()  # must return promptly (exact search capped) and fill the pool
        self.assertEqual(len(rt.launched), 32)

    def test_spec_without_attrs_replays_identically(self):
        m = DependencyManager(self.root / 'm.db')
        plain = TaskSpec('t', 'x', 'true', '/tmp', 'o', 'e', {})
        m.submit_task(plain)
        row = m.db.execute('SELECT spec FROM tasks').fetchone()[0]
        self.assertNotIn('attrs', json.loads(row))
        m.submit_task(plain)  # idempotent replay
        with self.assertRaises(ValueError):
            m.submit_task(TaskSpec('t', 'x', 'true', '/tmp', 'o', 'e', {}, attrs={'kind': 'md'}))


class DecouplingTests(unittest.TestCase):
    GENERIC = ['core.py', 'engine.py', 'policy.py', 'ledger.py', 'resources.py', 'strategy.py',
               'staging.py', 'dynamic.py', 'slurm.py', 'multinode.py']

    def test_generic_modules_do_not_import_dpgen_code(self):
        root = Path(__file__).resolve().parents[1]
        for name in self.GENERIC:
            tree = ast.parse((root / name).read_text())
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.ImportFrom):
                    mods = [node.module or '']
                elif isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                for mod in mods:
                    with self.subTest(module=name, imports=mod):
                        self.assertNotIn('dpgen', mod)

    def test_generic_scheduling_modules_do_not_parse_task_ids(self):
        root = Path(__file__).resolve().parents[1]
        for name in ['engine.py', 'policy.py', 'ledger.py', 'strategy.py']:
            text = (root / name).read_text()
            for needle in ("'.md.'", "'.fp.'", 'input.lammps', 'md.task', 'e3_'):
                with self.subTest(module=name, needle=needle):
                    self.assertNotIn(needle, text)


if __name__ == '__main__':
    unittest.main()
