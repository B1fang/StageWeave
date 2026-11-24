import json
import os
import tempfile
import unittest
from pathlib import Path
from taskbridge.core import DependencyManager, TaskSpec, LocalRuntime
from taskbridge.dpgen import OrderedSystemRelease, capture_tasks, check_version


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
    def test_native_md_and_fp_are_individual_specs_without_execution(self):
        import dpgen.generator.run as d
        import dpdispatcher.submission as submission
        check_version(d,submission)
        root=Path(__file__).resolve().parents[2]
        config=json.loads((root/'stageweave_p2/results/run_1146607/results/005/native_barrier/config.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            old=os.getcwd(); os.chdir(tmp)
            try:
                j=config['jdata']; m=config['mdata']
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
                fp=Path('iter.000000/02.fp');fp.mkdir()
                for i in range(2): (fp/f'task.000.{i:06d}').mkdir()
                with capture_tasks(d,0,'fp') as fps: d.run_fp(0,j,m)
                self.assertEqual(len(fps),2)
                self.assertTrue(all('INPUT' in s.contract['forward_files'] for s in fps))
                self.assertFalse(any(Path(tmp).rglob('model_devi.log')))
            finally: os.chdir(old)

if __name__=='__main__': unittest.main()
