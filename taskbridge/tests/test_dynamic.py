import tempfile,time,threading,unittest
from pathlib import Path
from taskbridge.model import TaskSpec
from taskbridge.state import DependencyManager
from taskbridge.scheduling import EventDrivenScheduler
from taskbridge.state import DynamicGraph

def task(i,scope): return TaskSpec(i,scope,'true','/tmp','o','e',{})

class DynamicTests(unittest.TestCase):
 def test_eager_future_scope_gate_and_idempotent_expansion(self):
  with tempfile.TemporaryDirectory() as d:
   m=DependencyManager(Path(d)/'m.db');g=DynamicGraph(m)
   m.submit_task(task('md0','md.s0'));m.submit_task(task('md1','md.s0'));m.seal_scope('md.s0')
   g.declare_future_scope('fp.s0',['md.s0'],'fp')
   with self.assertRaises(ValueError):g.expand_scope('fp.s0',[task('fp0','fp.s0')])
   for i in ['md0','md1']:a=m.begin(i);m.finish(i,a,0,True)
   g.expand_scope('fp.s0',[task('fp0','fp.s0')]);v=g.snapshot()['version'];g.expand_scope('fp.s0',[task('fp0','fp.s0')]);self.assertEqual(g.snapshot()['version'],v)
   g.seal_scope('fp.s0');a=m.begin('fp0');m.finish('fp0',a,0,True);g.refresh()
   snap=g.snapshot();self.assertEqual(snap['future_scopes'][0]['state'],'completed');self.assertIn('fp0',[e[2] for e in m.events_after()])
 def test_event_coalescing_and_slow_callback_does_not_block_tick(self):
  class S:
   def __init__(self):self.n=0
   def tick(self):self.n+=1
  s=S();e=EventDrivenScheduler(s,fallback_seconds=.02,workers=1)
  done=[]
  def slow(subject,payload):time.sleep(.08);done.append(subject)
  e.on('DAG_UPDATED',slow)
  for _ in range(10):e.publish('DAG_UPDATED','same')
  e.step();self.assertEqual(s.n,1);t=time.time();e.step();self.assertLess(time.time()-t,.04)
  time.sleep(.12);self.assertEqual(done,['same']);e.stop();e.executor.shutdown(wait=False)
 def test_fallback_epoch_without_event(self):
  class S:
   def __init__(self):self.n=0
   def tick(self):self.n+=1
  s=S();e=EventDrivenScheduler(s,fallback_seconds=.01);e.run(timeout=.035);self.assertGreaterEqual(s.n,2)
