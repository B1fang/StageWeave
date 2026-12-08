import json
import os
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from taskbridge.model import TaskSpec
from taskbridge.state import DependencyManager
from taskbridge.legacy.schedulers import NodeAwareScheduler
from taskbridge.model import NodeCapacity, PlacementRequest
from taskbridge.adapters.dpdispatcher import DispatcherStaging
from taskbridge.runtime import AllocationResources, MultiNodeSlurmRuntime
from taskbridge.scheduling import NodeResourceManager, task_request
from taskbridge.model import Resources


class MultiNodeLedgerTests(unittest.TestCase):
    def allocation(self):
        return AllocationResources([
            NodeCapacity('n01', Resources(16, 32768, 2)),
            NodeCapacity('n02', Resources(16, 32768, 2)),
            NodeCapacity('n03', Resources(16, 32768, 2)),
        ], allocation_id='42', source={'test': True})

    def test_discovery_requires_per_node_resources_and_expands_nodes(self):
        text = ('JobId=42 NumNodes=3 NumCPUs=48 MinMemoryNode=32G '
                'ReqTRES=cpu=48,mem=96G,node=3,gres/dcu=6 '
                'AllocTRES=cpu=48,mem=96G,node=3,gres/dcu=6 '
                'TresPerNode=gres/dcu:2')
        found = AllocationResources.from_environment(
            job_id='42', job_text=text,
            environ={'SLURM_JOB_NODELIST': 'n[01-03]',
                     'SLURM_JOB_CPUS_PER_NODE': '16(x3)',
                     'SLURM_MEM_PER_NODE': '32G'},
            hostnames=['n01', 'n02', 'n03'])
        self.assertEqual([n.name for n in found.nodes], ['n01', 'n02', 'n03'])
        self.assertEqual(found.nodes[1].capacity, Resources(16, 32768, 2))
        found_numeric = AllocationResources.from_environment(
            job_id='42', job_text=text,
            environ={'SLURM_JOB_NODELIST': 'n[01-03]',
                     'SLURM_JOB_CPUS_PER_NODE': '16(x3)',
                     'SLURM_MEM_PER_NODE': '16384'},
            hostnames=['n01', 'n02', 'n03'])
        self.assertEqual(found_numeric.nodes[0].capacity.memory_mib, 16384)

    def test_exclusivity_needs_no_oversubscribe_and_whole_nodes(self):
        job = ('JobId=7 NumNodes=2 NumCPUs={n} MinMemoryNode=480G OverSubscribe={o} '
               'AllocTRES=cpu={n},mem=960G,node=2,gres/dcu=16 TresPerNode=gres/dcu:8')
        nodes = 'NodeName=a CPUTot=128 RealMemory=510000\nNodeName=b CPUTot=128 RealMemory=510000\n'
        def discover(cpus, oversubscribe, node_text=nodes, **kw):
            return AllocationResources.from_environment(
                job_id='7', job_text=job.format(n=2 * cpus, o=oversubscribe),
                environ={'SLURM_JOB_NODELIST': 'a,b', 'SLURM_JOB_CPUS_PER_NODE': f'{cpus}(x2)',
                         'SLURM_MEM_PER_NODE': '491520'},
                hostnames=['a', 'b'], node_text=node_text, **kw)
        self.assertIs(discover(128, 'NO').exclusive, True)
        self.assertIs(discover(32, 'OK').exclusive, False)      # shared partial nodes
        self.assertIs(discover(32, 'NO').exclusive, False)      # not whole nodes
        self.assertIsNone(discover(128, 'NO', node_text='').exclusive)   # cannot verify
        self.assertTrue(discover(128, 'NO').as_dict()['exclusive'])
        with self.assertRaises(RuntimeError):
            discover(32, 'OK', require_exclusive=True)
        with self.assertRaises(RuntimeError):
            discover(128, 'NO', node_text='', require_exclusive=True)

    def test_gang_placement_is_atomic_and_ledger_returns_to_zero(self):
        ledger = NodeResourceManager(self.allocation())
        request = PlacementRequest(2, Resources(8, 16384, 1), ranks_per_node=2,
                                   cpus_per_rank=4, launcher='mpi')
        placement = ledger.place('mpi', request)
        self.assertEqual(placement.nodes, ('n01', 'n02'))
        self.assertEqual(ledger.free('n01'), Resources(8, 16384, 1))
        self.assertIsNone(ledger.place('too-large', PlacementRequest(
            2, Resources(16, 32768, 2))))
        self.assertNotIn('too-large', ledger.running)
        ledger.release('mpi')
        for free in ledger.free().values():
            self.assertEqual(free, Resources(16, 32768, 2))

    def test_distributed_total_joins_fragmented_nodes(self):
        ledger = NodeResourceManager([
            NodeCapacity('a', Resources(16, 40960, 2)),
            NodeCapacity('b', Resources(16, 40960, 2)),
        ])
        # Reserve half of each node independently to create fragmentation.
        ledger.reserve_fixed('half-a', {'a': Resources(8, 20480, 1)})
        ledger.reserve_fixed('half-b', {'b': Resources(8, 20480, 1)})
        total = PlacementRequest(2, Resources(8, 20480, 1), ranks_per_node=2,
                                 cpus_per_rank=4, launcher='mpi',
                                 total_resources=Resources(16, 40960, 2),
                                 distributed=True)
        placement = ledger.place('fragmented-mpi', total)
        self.assertIsNotNone(placement)
        self.assertEqual(placement.nodes, ('a', 'b'))
        self.assertEqual(placement.resources_by_node,
                         {'a': Resources(8, 20480, 1), 'b': Resources(8, 20480, 1)})

    def test_distributed_total_uses_nonuniform_free_fragments(self):
        ledger = NodeResourceManager([
            NodeCapacity('a', Resources(16, 65536, 1)),
            NodeCapacity('b', Resources(16, 65536, 3)),
        ])
        # Leave 16/60/1 on a and 16/20/3 on b.
        ledger.reserve_fixed('occupy-a', {'a': Resources(0, 4096, 0)})
        ledger.reserve_fixed('occupy-b', {'b': Resources(0, 45056, 0)})
        request = PlacementRequest(2, Resources(0, 0, 0), ranks_per_node=1,
                                   cpus_per_rank=1, launcher='mpi',
                                   total_resources=Resources(32, 81920, 4),
                                   distributed=True)
        placement = ledger.place('nonuniform', request)
        self.assertEqual(placement.resources_by_node,
                         {'a': Resources(16, 61440, 1),
                          'b': Resources(16, 20480, 3)})

    def test_distributed_split_couples_memory_to_ranks(self):
        # A 16-rank MPI FP over CPU fragments 10 + 6: both components must get
        # real ranks and a non-zero memory share (``--mem=0`` = whole node).
        ledger = NodeResourceManager([
            NodeCapacity('a', Resources(64, 200000, 4)),
            NodeCapacity('b', Resources(64, 200000, 4)),
        ])
        ledger.reserve_fixed('md-a', {'a': Resources(54, 100000, 4)})
        ledger.reserve_fixed('md-b', {'b': Resources(58, 100000, 4)})
        request = PlacementRequest(0, Resources(0, 0, 0), ranks_per_node=1,
                                   cpus_per_rank=1, launcher='mpi',
                                   total_resources=Resources(16, 32768, 0),
                                   distributed=True)
        placement = ledger.place('fp', request)
        shares = placement.resources_by_node
        self.assertEqual(sorted(r.cpus for r in shares.values()), [6, 10])
        for r in shares.values():
            self.assertGreaterEqual(r.memory_mib, 32768 * r.cpus // 16 // 2)
        self.assertEqual(sum(r.memory_mib for r in shares.values()), 32768)

    def test_distributed_split_uses_whole_ranks(self):
        free = {'a': Resources(3, 8192, 0), 'b': Resources(8, 8192, 0)}
        split = NodeResourceManager._allocate_total(
            Resources(8, 8192, 0), ('a', 'b'), free, Resources(0, 0, 0), cpus_per_rank=2)
        self.assertEqual(split['a'].cpus, 2)
        self.assertEqual(split['b'].cpus, 6)
        # A node that cannot host one whole rank is not a valid component.
        self.assertIsNone(NodeResourceManager._allocate_total(
            Resources(8, 8192, 0), ('a', 'b'), {'a': Resources(1, 8192, 0), 'b': Resources(8, 8192, 0)},
            Resources(0, 0, 0), cpus_per_rank=2))

    def test_auto_node_count_selects_a_feasible_subset(self):
        ledger = NodeResourceManager([
            NodeCapacity('a', Resources(8, 8192, 1)),
            NodeCapacity('b', Resources(8, 8192, 1)),
            NodeCapacity('c', Resources(8, 8192, 1)),
        ])
        request = PlacementRequest(0, Resources(0, 0, 0), ranks_per_node=1,
                                   cpus_per_rank=1, launcher='mpi',
                                   total_resources=Resources(16, 16384, 2),
                                   distributed=True)
        placement = ledger.place('auto', request)
        self.assertEqual(placement.nodes, ('a', 'b'))

    def test_task_spec_can_request_automatic_node_count(self):
        from taskbridge.scheduling import task_request
        task = TaskSpec('auto', 'scope', 'true', '.', 'out', 'err', {},
                        distributed=True, auto_nodes=True,
                        total_cpus=16, total_memory_mib=16384, total_dcus=2,
                        launcher='mpi')
        request = task_request(task, lambda _: Resources(1, 1, 0))
        self.assertEqual(request.nodes, 0)
        self.assertTrue(request.distributed)

    def test_dpgen_rank_relayout_switch_controls_nonuniform_placement(self):
        from taskbridge.adapters.dpgen import set_rank_relayout
        task = TaskSpec(
            'dpgen-md', 'scope', 'lmp', '.', 'out', 'err',
            {'execution': {'status': 'resolved', 'placement_policy': 'remap',
                           'rank_relayout_supported': True,
                           'rank_relayout_enabled': False}},
            nodes=2, ranks_per_node=2, cpus_per_rank=2,
            memory_per_node_mib=8192, dcus_per_node=1,
            launcher='srun', distributed=True, total_ranks=4,
            total_cpus=8, total_memory_mib=16384, total_dcus=2, relayout='fixed')
        off = task_request(task, lambda _: Resources(4, 8192, 1))
        self.assertIsNone(off.total_resources)
        on_task = set_rank_relayout(task, True)
        on = task_request(on_task, lambda _: Resources(4, 8192, 1))
        self.assertEqual(on.total_resources, Resources(8, 16384, 2))
        ledger = NodeResourceManager([
            NodeCapacity('a', Resources(2, 8192, 1)),
            NodeCapacity('b', Resources(6, 8192, 1)),
        ])
        self.assertIsNone(ledger.place('off', off))
        placement = ledger.place('on', on)
        self.assertEqual(placement.resources_by_node,
                         {'a': Resources(2, 8192, 1), 'b': Resources(6, 8192, 1)})
        with self.assertRaises(ValueError): set_rank_relayout(
            replace(task, contract={'execution': {'rank_relayout_supported': False}}), True)

    def test_single_node_task_cannot_fake_distributed_total(self):
        ledger = NodeResourceManager([
            NodeCapacity('a', Resources(16, 40960, 2)),
            NodeCapacity('b', Resources(16, 40960, 2)),
        ])
        request = PlacementRequest(1, Resources(0, 0, 0), total_resources=Resources(32, 81920, 4), distributed=True)
        self.assertIsNone(ledger.place('single-process', request))

    def test_task_spec_total_resources_require_distributed_capability(self):
        task = TaskSpec('single-process', 'scope', 'true', '.', 'out', 'err', {},
                        total_cpus=32, total_memory_mib=81920, total_dcus=4)
        with self.assertRaisesRegex(ValueError, 'distributed=True'):
            from taskbridge.scheduling import task_request
            task_request(task, lambda _: Resources(1, 1, 0))

    def test_original_only_fallback_reserves_stage_cpus_as_one_step(self):
        task = TaskSpec('opaque', 's', 'wrapper', '.', 'o', 'e',
                        {'execution': {'placement_policy': 'original_only'}})
        request = task_request(task, lambda _: Resources(8, 20480, 1))
        self.assertEqual(request.ranks_per_node, 1)
        self.assertEqual(request.cpus_per_rank, 8)
        self.assertEqual(request.resources, Resources(8, 20480, 1))

    def test_best_fit_respects_stable_node_order(self):
        ledger = NodeResourceManager(self.allocation())
        request = PlacementRequest(1, Resources(8, 16384, 1))
        self.assertEqual(ledger.place('a', request, ['n03', 'n02', 'n01']).nodes,
                         ('n03',))

    def test_node_aware_scheduler_runs_task_as_one_gang(self):
        class Runtime:
            def launch(self, task, attempt, placement):
                return {'task': task, 'attempt': attempt, 'placement': placement,
                        'started': 1.0}

            def collect(self, handle, validate):
                return None

        with tempfile.TemporaryDirectory() as tmp:
            manager = DependencyManager(Path(tmp) / 'state.db')
            task = TaskSpec('mpi', 'scope', 'true', tmp, 'out', 'err', {},
                            nodes=2, ranks_per_node=2, cpus_per_rank=4,
                            memory_per_node_mib=16384, dcus_per_node=0,
                            launcher='mpi')
            manager.submit_task(task)
            ledger = NodeResourceManager(self.allocation())
            scheduler = NodeAwareScheduler(manager, Runtime(), ledger,
                                           lambda _: Resources(1, 1, 0),
                                           lambda _: True, Path(tmp) / 'journal')
            scheduler.tick()
            self.assertEqual(list(scheduler.active), ['mpi'])
            self.assertEqual(scheduler.active['mpi']['placement'].nodes,
                             ('n01', 'n02'))
            self.assertEqual(ledger.running['mpi'].request.nodes, 2)

    def test_runtime_builds_real_multinode_step(self):
        class Proc:
            def poll(self): return None

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'SLURM_JOB_ID': '77'}):
            runtime = MultiNodeSlurmRuntime(tmp, '77', staging=DispatcherStaging())
            task = TaskSpec('mpi', 'scope', 'echo mpi', tmp, 'out', 'err', {})
            placement = __import__('taskbridge.model', fromlist=['Placement']).Placement(
                'mpi', ('n01', 'n02'), PlacementRequest(2, Resources(4, 8192, 0),
                                                         ranks_per_node=2,
                                                         cpus_per_rank=2,
                                                         launcher='mpi'),
                {'n01': Resources(4, 8192, 0), 'n02': Resources(4, 8192, 0)})
            with patch('taskbridge.runtime.multinode.subprocess.Popen', return_value=Proc()) as popen:
                handle = runtime.launch(task, 1, placement)
            command = popen.call_args.args[0]
            self.assertIn('--nodes=2', command)
            self.assertIn('--nodelist=n01,n02', command)
            self.assertIn('--ntasks-per-node=2', command)
            self.assertIn('--mpi=pmix', command)
            self.assertIn('--gres=none', command)
            self.assertEqual(command[-2], 'bash')
            self.assertTrue(command[-1].endswith('/payload.sh'))
            payload_script = Path(command[-1])
            self.assertIn('echo mpi', payload_script.read_text())
            self.assertNotIn('bash -c', payload_script.read_text())
            self.assertEqual(json.loads((Path(tmp) / 'mpi' / '1' / 'step_spec.json').read_text())['placement']['nodes'], ['n01', 'n02'])
            handle['log'].close()

    def test_runtime_uses_normalized_launcher_payload_once(self):
        class Proc:
            def poll(self): return None

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'SLURM_JOB_ID': '770'}):
            runtime = MultiNodeSlurmRuntime(tmp, '770', staging=DispatcherStaging())
            task = TaskSpec(
                'parsed', 'scope',
                'srun -N2 -n4 -c2 lmp -in input.lammps',
                tmp, 'out', 'err',
                {'execution': {'status': 'resolved', 'launcher': 'srun',
                                'payload': 'lmp -in input.lammps'},
                 'forward_files': [], 'backward_files': []},
                nodes=2, ranks_per_node=2, cpus_per_rank=2,
                launcher='srun', distributed=True)
            from taskbridge.model import Placement
            placement = Placement('parsed', ('n01', 'n02'),
                                  PlacementRequest(2, Resources(4, 8192, 0),
                                                   ranks_per_node=2,
                                                   cpus_per_rank=2,
                                                   launcher='mpi'),
                                  {'n01': Resources(4, 8192, 0),
                                   'n02': Resources(4, 8192, 0)})
            with patch('taskbridge.runtime.multinode.subprocess.Popen', return_value=Proc()) as popen:
                handle = runtime.launch(task, 1, placement)
            command = popen.call_args.args[0]
            self.assertEqual(command[-2], 'bash')
            payload_script = Path(command[-1])
            self.assertIn('lmp -in input.lammps', payload_script.read_text())
            self.assertNotIn('srun -N2', payload_script.read_text())
            handle['log'].close()

    def test_runtime_selects_restart_branch_after_staging(self):
        class Proc:
            def poll(self): return None

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'SLURM_JOB_ID': '771'}):
            native = Path(tmp) / 'native'; native.mkdir()
            (native / 'dpgen.restart.10000').write_text('restart')
            execution = {
                'status': 'resolved', 'launcher': 'srun',
                'conditional': {'marker': 'dpgen.restart.10000',
                                'when_absent': 'lmp -v restart 0',
                                'when_present': 'lmp -v restart 1',
                                'absent_label': 'restart=0', 'present_label': 'restart=1'},
            }
            task = TaskSpec('restart', 'scope', 'opaque original command', str(native), 'out', 'err',
                            {'work_base': str(native), 'forward_files': [], 'backward_files:': [],
                             'execution': execution},
                            nodes=1, ranks_per_node=2, cpus_per_rank=2,
                            launcher='srun', distributed=True, total_ranks=2)
            from taskbridge.model import Placement
            placement = Placement('restart', ('n01',),
                                  PlacementRequest(1, Resources(4, 8192, 0),
                                                   ranks_per_node=2, cpus_per_rank=2,
                                                   launcher='mpi'),
                                  {'n01': Resources(4, 8192, 0)})
            runtime = MultiNodeSlurmRuntime(tmp, '771', staging=DispatcherStaging())
            with patch('taskbridge.runtime.multinode.subprocess.Popen', return_value=Proc()) as popen:
                handle = runtime.launch(task, 1, placement)
            command = popen.call_args.args[0]
            payload_script = Path(command[-1]).read_text()
            self.assertIn('lmp -v restart 1', payload_script)
            self.assertNotIn('lmp -v restart 0', payload_script)
            spec = json.loads((Path(tmp) / 'restart' / '1' / 'step_spec.json').read_text())
            self.assertEqual(spec['payload_label'], 'restart=1')
            handle['log'].close()

    def test_runtime_preserves_composite_shell_payload_verbatim(self):
        class Proc:
            def poll(self): return None

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'SLURM_JOB_ID': '772'}):
            native = Path(tmp) / 'native'; native.mkdir()
            payload = "if [ -f marker ]; then echo old; else echo new > marker; fi && echo done"
            task = TaskSpec('composite', 'scope', payload, str(native), 'out', 'err',
                            {'work_base': str(native), 'forward_files': [], 'backward_files': []})
            from taskbridge.model import Placement
            placement = Placement('composite', ('n01',),
                                  PlacementRequest(1, Resources(2, 8192, 0),
                                                   ranks_per_node=1, cpus_per_rank=2,
                                                   launcher='shell'),
                                  {'n01': Resources(2, 8192, 0)})
            runtime = MultiNodeSlurmRuntime(tmp, '772', staging=DispatcherStaging())
            with patch('taskbridge.runtime.multinode.subprocess.Popen', return_value=Proc()) as popen:
                handle = runtime.launch(task, 1, placement)
            script = Path(popen.call_args.args[0][-1]).read_text()
            self.assertIn(payload, script)
            self.assertIn('exec >', script)
            self.assertNotIn(payload + ' >', script)
            subprocess.run(['bash', str(popen.call_args.args[0][-1])],
                           cwd=handle['work'], check=True)
            self.assertEqual((handle['work'] / 'marker').read_text(), 'new\n')
            self.assertEqual((handle['work'] / 'out').read_text(), 'done\n')
            handle['log'].close()

    def test_runtime_stages_and_collects_dispatcher_contract(self):
        class Proc:
            def poll(self): return 0

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'SLURM_JOB_ID': '78'}):
            native = Path(tmp) / 'native'; native.mkdir()
            (native / 'input.dat').write_text('input')
            task = TaskSpec('mpi-contract', 'scope',
                            'cp input.dat result.dat', str(native), 'out', 'err',
                            {'work_base': str(native), 'forward_common_files': [],
                             'forward_files': ['input.dat'],
                             'backward_files': ['result.dat']})
            from taskbridge.model import Placement
            placement = Placement('mpi-contract', ('n01', 'n02'),
                                  PlacementRequest(2, Resources(1, 1024, 0),
                                                   ranks_per_node=1, launcher='mpi'),
                                  {'n01': Resources(1, 1024, 0),
                                   'n02': Resources(1, 1024, 0)})
            runtime = MultiNodeSlurmRuntime(tmp, '78', staging=DispatcherStaging())
            with patch('taskbridge.runtime.multinode.subprocess.Popen', return_value=Proc()) as popen:
                handle = runtime.launch(task, 1, placement)
            self.assertEqual((handle['work'] / 'input.dat').read_text(), 'input')
            (handle['work'] / 'result.dat').write_text('output')
            result = runtime.collect(handle, lambda _: True)
            self.assertEqual(result, (0, True))
            self.assertEqual((native / 'result.dat').read_text(), 'output')
            self.assertIn('--chdir=' + str(handle['work']), popen.call_args.args[0])

    def test_runtime_builds_heterogeneous_mpi_step(self):
        class Proc:
            def poll(self): return None

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'SLURM_JOB_ID': '79'}):
            task = TaskSpec('hetero', 'scope', 'echo mpi', tmp, 'out', 'err', {},
                            nodes=2, ranks_per_node=1, cpus_per_rank=2,
                            launcher='mpi', distributed=True,
                            total_cpus=10, total_memory_mib=81920, total_dcus=4)
            from taskbridge.model import Placement
            placement = Placement('hetero', ('n01', 'n02'),
                                  PlacementRequest(2, Resources(0, 0, 0),
                                                   ranks_per_node=1, cpus_per_rank=2,
                                                   launcher='mpi',
                                                   total_resources=Resources(10, 81920, 4),
                                                   distributed=True),
                                  {'n01': Resources(6, 61440, 1),
                                   'n02': Resources(4, 20480, 3)})
            runtime = MultiNodeSlurmRuntime(tmp, '79', staging=DispatcherStaging())
            with patch('taskbridge.runtime.multinode.subprocess.Popen', return_value=Proc()) as popen:
                handle = runtime.launch(task, 1, placement)
            command = popen.call_args.args[0]
            self.assertIn(':', command)
            self.assertIn('--mem=61440M', command)
            self.assertIn('--mem=20480M', command)
            self.assertIn('--gres=dcu:3', command)
            self.assertEqual(command.count('--chdir=' + str(handle['work'])), 2)
            handle['log'].close()


if __name__ == '__main__':
    unittest.main()
