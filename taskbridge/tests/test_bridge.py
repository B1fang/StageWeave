import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from taskbridge.model import TaskSpec
from taskbridge.runtime import LocalRuntime
from taskbridge.state import DependencyManager
from taskbridge.adapters.dpgen import OrderedSystemRelease, capture_tasks, check_version


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        self.m = DependencyManager(self.path/'state.db')
    def tearDown(self):
        self.m.db.close(); self.tmp.cleanup()
    def spec(self, name, scope='md0', command='true'):
        return TaskSpec(name,scope,command,str(self.path),'out','err',{})
    def succeed(self, name):
        attempt=self.m.begin(name); self.m.finish(name,attempt,0,True)
    def test_seal_and_multiple_members(self):
        self.m.submit_task(self.spec('a')); self.m.submit_task(self.spec('b'))
        self.succeed('a'); self.succeed('b')
        self.assertFalse(any(k=='scope_completed' for _,k,_ in self.m.events_after()))
        self.m.seal_scope('md0')
        self.assertEqual(sum(k=='scope_completed' for _,k,_ in self.m.events_after()),1)
        with self.assertRaises(ValueError): self.m.submit_task(self.spec('c'))
    def test_validation_retry_and_stale_attempt(self):
        self.m.submit_task(self.spec('a')); self.m.seal_scope('md0')
        attempt=self.m.begin('a'); self.m.finish('a',attempt,0,False)
        self.assertFalse(any(k=='scope_completed' for _,k,_ in self.m.events_after()))
        self.m.retry('a'); attempt2=self.m.begin('a')
        with self.assertRaises(ValueError): self.m.finish('a',attempt,0,True)
        self.m.finish('a',attempt2,0,True); self.m.finish('a',attempt2,0,True)
        self.assertEqual(sum(k=='scope_completed' for _,k,_ in self.m.events_after()),1)
    def test_atomic_release_replay_and_reopen(self):
        task=self.spec('fp', 'fp0'); self.m.release_scope('fp0',[task])
        self.m.release_scope('fp0',[task]); self.succeed('fp')
        other=DependencyManager(self.path/'state.db')
        try: self.assertEqual(other.events_after(),self.m.events_after())
        finally: other.db.close()
        with self.assertRaises(ValueError): self.m.release_scope('fp0',[])
        self.m.release_scope('zero',[])
        self.assertTrue(any(k=='scope_completed' and s=='zero' for _,k,s in self.m.events_after()))
    def test_task_dependencies(self):
        self.m.submit_task(self.spec('a')); self.m.submit_task(self.spec('b'),['a'])
        self.assertEqual([x.id for x in self.m.ready_tasks()],['a'])
        self.succeed('a'); self.assertEqual([x.id for x in self.m.ready_tasks()],['b'])
    def test_inverse_system_completion_does_not_serialize_fp(self):
        adapter=OrderedSystemRelease([0,1]); selected=[]
        def select(sid):
            selected.append(sid); return [self.spec('fp'+str(sid),'fp'+str(sid))]
        adapter.on_completed(1,select,self.m,lambda s:'fp'+str(s))
        self.assertEqual(selected,[])
        adapter.on_completed(0,select,self.m,lambda s:'fp'+str(s))
        self.assertEqual(selected,[0,1]); self.assertEqual(len(self.m.ready_tasks()),2)
        adapter.on_completed(0,select,self.m,lambda s:'fp'+str(s)); self.assertEqual(selected,[0,1])
    def test_real_local_command_requires_validator(self):
        task=self.spec('local',command="printf actual > result")
        code,valid=LocalRuntime().execute(task,lambda t:(Path(t.cwd)/'result').read_text()=='actual')
        self.assertEqual((code,valid),(0,True))


class NativeCaptureTests(unittest.TestCase):
    def test_dpgen_md_command_exposes_task_level_relayout_switch(self):
        import types
        import taskbridge.adapters.dpgen.capture as bridge
        from taskbridge.adapters.dpgen import set_rank_relayout
        from taskbridge.scheduling import task_request
        from taskbridge.model import Resources

        launcher = 'srun -N2 -n4 -c2 --mpi=pmix lmp -in input.lammps'
        body = ('{ if [ ! -f dpgen.restart.10000 ]; then ' + launcher +
                ' -v restart 0; else ' + launcher +
                ' -v restart 1; fi }')
        command = '/bin/bash -c ' + __import__('shlex').quote(body)

        class NativeTask:
            task_work_path = 'task.000.000000'
            forward_files = ['input.lammps']
            backward_files = ['model_devi.out']
            outlog = errlog = 'model_devi.log'
            def __init__(self): self.command = command

        class Submission:
            belonging_tasks = [NativeTask()]
            def generate_jobs(self): return None

        fake = types.SimpleNamespace()
        def original(mdata_machine, mdata_resources, commands, work_path,
                     run_tasks, group_size, forward_common_files,
                     forward_files, backward_files, outlog, errlog):
            return Submission()
        fake.make_submission = original
        base = Path(tempfile.mkdtemp())
        try:
            with patch.object(bridge, 'check_version', lambda *_: None):
                with bridge.capture_tasks(fake, 0, 'md') as specs:
                    sub = fake.make_submission({'remote_root': str(base)},
                        {'number_node': 2, 'cpu_per_node': 8, 'gpu_per_node': 0,
                         'group_size': 1, 'para_deg': 1}, [command], str(base),
                        ['task.000.000000'], 1, [], ['input.lammps'],
                        ['model_devi.out'], 'model_devi.log', 'model_devi.log')
                    sub.run_submission()
            self.assertEqual(len(specs), 1)
            task = specs[0]
            self.assertTrue(task.contract['execution']['rank_relayout_supported'])
            self.assertFalse(task.contract['execution']['rank_relayout_enabled'])
            self.assertEqual(task.total_ranks, 4)
            self.assertIsNone(task_request(task, lambda _: Resources(8, 8192, 0)).total_resources)
            self.assertIsNotNone(task_request(set_rank_relayout(task, True),
                                              lambda _: Resources(8, 8192, 0)).total_resources)
        finally:
            import shutil; shutil.rmtree(base)

    def test_native_train_capture_registers_model_scope(self):
        import types
        import taskbridge.adapters.dpgen.capture as bridge

        class NativeTask:
            def __init__(self, name):
                self.task_work_path=name
                self.command='dp train input.json && dp freeze'
                self.forward_files=['input.json']
                self.backward_files=['lcurve.out','checkpoint','frozen_model.pth','model.ckpt.pt']
                self.outlog='train.log'; self.errlog='train.log'

        class NativeSubmission:
            def __init__(self, tasks): self.belonging_tasks=tasks
            def run_submission(self): raise AssertionError('capture must prevent execution')

        fake=types.SimpleNamespace()
        def original(mdata_machine,mdata_resources,commands,work_path,run_tasks,
                     group_size,forward_common_files,forward_files,backward_files,
                     outlog,errlog):
            return NativeSubmission([NativeTask(x) for x in run_tasks])
        fake.make_submission=original
        base=Path(tempfile.mkdtemp())
        try:
            with patch.object(bridge,'check_version',lambda *_:None):
                with bridge.capture_tasks(fake,0,'train') as specs:
                    sub=fake.make_submission({}, {'cpu_per_node':4,'gpu_per_node':1},
                        ['dp train'],str(base),['task.000','task.001'],1,
                        ['data.init/initial/set.000'],['input.json'],
                        ['lcurve.out','checkpoint','frozen_model.pth','model.ckpt.pt'],
                        'train.log','train.log')
                    sub.run_submission()
            self.assertEqual([x.id for x in specs],['iter0.train.task.000','iter0.train.task.001'])
            self.assertEqual({x.scope for x in specs},{'iter0.train'})
            self.assertIn('frozen_model.pth',specs[0].contract['backward_files'])
            self.assertEqual(specs[0].placement_policy, 'original_only')
            self.assertEqual(specs[0].contract['execution']['status'], 'original_only')
            self.assertIn('composite', specs[0].contract['execution']['reason'])
        finally:
            import shutil; shutil.rmtree(base)

    def test_native_md_and_fp_are_individual_specs_without_execution(self):
        import dpgen.generator.run as d
        import dpdispatcher.submission as submission
        from taskbridge.adapters.dpgen import set_rank_relayout
        from taskbridge.scheduling import task_request
        from taskbridge.model import Resources
        check_version(d,submission)
        root=Path(__file__).resolve().parents[2]
        config=json.loads((root/'experiments/p2/results/run_1146607/results/005/native_barrier/config.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            old=os.getcwd(); os.chdir(tmp)
            try:
                j=config['jdata']; m=config['mdata']
                m['model_devi']['command'] = (
                    'srun -N2 -n4 -c2 --mpi=pmix lmp -in input.lammps')
                m['model_devi']['resources'].update(
                    number_node=2, cpu_per_node=8, gpu_per_node=0,
                    group_size=1, para_deg=1)
                for kind in ['train','model_devi','fp']:
                    m[kind]['machine']['remote_root']=str(Path(tmp)/'remote'/kind)
                m=d.convert_mdata(m)
                md=Path('iter.000000/01.model_devi');md.mkdir(parents=True)
                (md/'cur_job.json').write_text('{"ensemble":"nve"}')
                for i in range(2): (md/f'graph.{i:03d}.pth').touch()
                for i in range(20): (md/f'task.000.{i:06d}').mkdir()
                original=d.make_submission
                with capture_tasks(d,0,'md') as specs: d.run_model_devi(0,j,m)
                self.assertIs(d.make_submission,original)
                self.assertEqual(len(specs),20)
                self.assertEqual(len({s.id for s in specs}),20)
                self.assertTrue(all(s.scope=='iter0.md.system0' for s in specs))
                self.assertTrue(all('restart 1' in s.command and 'restart 0' in s.command for s in specs))
                self.assertTrue(all('graph.000.pth' in s.contract['forward_common_files'] for s in specs))
                self.assertTrue(all(s.contract['execution']['rank_relayout_supported'] for s in specs))
                # Scheduler-visible application attributes come from the Adapter.
                self.assertTrue(all(s.attrs['kind']=='md' and s.attrs['group']=='system0' and s.attrs['cpus']==8 for s in specs))
                off = task_request(specs[0], lambda _: Resources(8, 8192, 0))
                on = task_request(set_rank_relayout(specs[0], True),
                                  lambda _: Resources(8, 8192, 0))
                self.assertIsNone(off.total_resources)
                self.assertIsNotNone(on.total_resources)
                fp=Path('iter.000000/02.fp');fp.mkdir()
                for i in range(2): (fp/f'task.000.{i:06d}').mkdir()
                with capture_tasks(d,0,'fp') as fps: d.run_fp(0,j,m)
                self.assertEqual(len(fps),2)
                self.assertTrue(all(s.attrs['kind']=='fp' for s in fps))
                self.assertTrue(all('INPUT' in s.contract['forward_files'] for s in fps))
                self.assertFalse(any(Path(tmp).rglob('model_devi.log')))
            finally: os.chdir(old)

if __name__=='__main__': unittest.main()
