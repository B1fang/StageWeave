import tempfile,json,unittest
from types import SimpleNamespace
from pathlib import Path
from taskbridge.model import TaskSpec
from taskbridge.adapters.dpgen import JointPriority
from taskbridge.scheduling import EMAPredictor, ResourcePacking
from taskbridge.model import Resources
from taskbridge.adapters.dpgen import dpgen_features, dpgen_history_features

def t(i,kind='md'):
 return TaskSpec(f'iter0.{kind}.task.{i:03d}.000000',f's{i}','true','/tmp','o','e',{'resources':{'cpus':4,'dcus':1 if kind=='md' else 0}})
class RuleTests(unittest.TestCase):
 def test_ema_only_completed_updates(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'h.json';p.write_text('[{"kind":"md","cpus":4,"dcus":1,"atoms":32,"steps":1200,"compute_s":12}]')
   e=EMAPredictor(p,Path(d)/'e.jsonl',features=dpgen_features,history=dpgen_history_features);x=t(0);before=e.predict(x).seconds;e.observe(x,24,e.predict(x));after=e.predict(x).seconds
   self.assertGreater(after,before);self.assertEqual(len((Path(d)/'e.jsonl').read_text().splitlines()),1)
 def test_joint_priority_barrier_and_packing(self):
  with tempfile.TemporaryDirectory() as d:
   h=Path(d)/'h.json';h.write_text('[]');e=EMAPredictor(h,features=dpgen_features,history=dpgen_history_features)
   md=t(0);fp=t(1,'fp');rank=JointPriority(e).rank([md,fp],[{'id':md.id,'state':'pending'},{'id':fp.id,'state':'pending'}]);self.assertEqual(rank[0]['task'].id,fp.id)
   pack=ResourcePacking(lambda x:Resources(4,8,1 if '.md.' in x.id else 0));chosen=pack.select(rank,Resources(8,16,1));self.assertEqual(len(chosen),2)

 def test_equal_priority_uses_ready_rank_not_task_id_or_search_order(self):
  # The production first epoch has 32 MD candidates and two DCUs.  Keep the
  # list in Ready Queue order and make every primary objective exactly equal.
  ranked=[{'task':t(i),'score':3.0208333333333335} for i in range(32)]
  pack=ResourcePacking(lambda x:Resources(4,8192,1))
  free=Resources(16,40960,2)
  forward=pack._select_indices(ranked,free,include_first=False)
  reverse=pack._select_indices(ranked,free,include_first=True)
  self.assertEqual(forward,(0,1))
  self.assertEqual(reverse,(0,1))
  chosen=pack.select(ranked,free)
  self.assertEqual([x['task'].id for x in chosen],[ranked[0]['task'].id,ranked[1]['task'].id])
  # Deliberately make IDs disagree with Ready Queue order.  IDs must not be
  # consulted by the packing tie-break.
  weird=[{'task':SimpleNamespace(id=name),'score':3.0208333333333335} for name in ('task-z','task-a','task-b')]
  self.assertEqual([x['task'].id for x in pack.select(weird,Resources(8,16384,2))],['task-z','task-a'])

 def test_priority_still_beats_tie_break(self):
  ranked=[{'task':t(0),'score':3.0},{'task':t(1),'score':9.0}]
  pack=ResourcePacking(lambda x:Resources(4,8192,1))
  chosen=pack.select(ranked,Resources(4,8192,1))
  self.assertEqual([x['task'].id for x in chosen],[ranked[1]['task'].id])

 def test_packing_respects_all_resource_dimensions(self):
  ranked=[{'task':t(0),'score':2.0},{'task':t(1),'score':2.0},{'task':t(2),'score':2.0}]
  requests={x['task'].id:Resources(4,8192,1) for x in ranked}
  pack=ResourcePacking(lambda x:requests[x.id])
  free=Resources(8,16384,2)
  chosen=pack.select(ranked,free)
  used=Resources(sum(requests[x['task'].id].cpus for x in chosen),
                 sum(requests[x['task'].id].memory_mib for x in chosen),
                 sum(requests[x['task'].id].dcus for x in chosen))
  self.assertTrue(used.fits(free))
  self.assertEqual(len(chosen),2)
