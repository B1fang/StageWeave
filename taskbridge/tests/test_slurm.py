import json,tempfile,unittest
from pathlib import Path
from taskbridge.model import TaskSpec
from taskbridge.state import DependencyManager
from taskbridge.model import Resources
from taskbridge.legacy.schedulers import FIFOScheduler
from taskbridge.runtime import contract_copy
from taskbridge.scheduling import ETAPredictor
from taskbridge.adapters.dpgen import dpgen_features, dpgen_history_features

class RuntimeTests(unittest.TestCase):
 def test_eta_uses_closed_history_and_records_online_error(self):
  with tempfile.TemporaryDirectory() as tmp:
   hist=Path(tmp)/'history.json';hist.write_text('[{"kind":"md","cpus":4,"dcus":1,"atoms":32,"steps":1200,"compute_s":12.0}]')
   p=ETAPredictor(hist,Path(tmp)/'errors.jsonl',features=dpgen_features,history=dpgen_history_features)
   t=TaskSpec('iter0.md.task.000.000000','s','true',tmp,'','',{'resources':{'cpu_per_node':4,'gpu_per_node':1}})
   e=p.predict(t);self.assertFalse(e.cold_start);self.assertAlmostEqual(e.seconds,12.0)
   rec=p.observe(t,18.0,e);self.assertEqual(rec['actual_s'],18.0)
   self.assertEqual(len((Path(tmp)/'errors.jsonl').read_text().splitlines()),1)
 def test_copy_contract_preserves_parent_common_and_glob(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'src/traj').mkdir(parents=True);(root/'src/traj/0.dump').write_text('real')
   (root/'src/model.pth').write_text('weights');(root/'src/alias').symlink_to(root/'src/model.pth')
   files=contract_copy(root/'src',root/'dst',['traj','*.pth','alias'])
   self.assertEqual((root/'dst/traj/0.dump').read_text(),'real')
   self.assertFalse((root/'dst/alias').is_symlink())
   with self.assertRaises(FileNotFoundError):contract_copy(root/'src',root/'dst',['missing'])
   with self.assertRaises(ValueError):contract_copy(root/'src',root/'dst',['../escape'])
 def test_fifo_registration_order_and_resource_bypass(self):
  class Runtime:
   def launch(self,task,attempt,resources):return dict(task=task,attempt=attempt,resources=resources)
   def collect(self,h,validate):return None
  with tempfile.TemporaryDirectory() as tmp:
   m=DependencyManager(Path(tmp)/'state.db')
   for key in ['z_old_gpu','a_blocked_gpu','b_cpu']:
    m.submit_task(TaskSpec(key,'scope','true',tmp,'log','log',{}))
   scheduler=FIFOScheduler(m,Runtime(),Resources(8,16384,1),lambda t:Resources(4,8192,0 if t.id=='b_cpu' else 1),lambda t:True,Path(tmp)/'journal')
   scheduler.tick()
   self.assertEqual(list(scheduler.active),['z_old_gpu','b_cpu'])
   self.assertEqual(scheduler.free(),Resources(0,0,0));m.db.close()

 def test_task_start_log_distinguishes_before_after_free_capacity(self):
  class Runtime:
   def launch(self,task,attempt,resources):return dict(task=task,attempt=attempt,resources=resources)
   def collect(self,h,validate):return None
  with tempfile.TemporaryDirectory() as tmp:
   m=DependencyManager(Path(tmp)/'state.db')
   m.submit_task(TaskSpec('a','scope','true',tmp,'log','log',{}))
   journal=Path(tmp)/'journal'
   scheduler=FIFOScheduler(m,Runtime(),Resources(8,16384,1),lambda t:Resources(4,8192,1),lambda t:True,journal)
   scheduler.tick()
   row=json.loads(journal.read_text().splitlines()[0])
   self.assertEqual(row['free_semantics'],'after_start')
   self.assertEqual(row['free_before'],{'cpus':8,'memory_mib':16384,'dcus':1})
   self.assertEqual(row['free_after'],{'cpus':4,'memory_mib':8192,'dcus':0})
   self.assertEqual(row['capacity'],{'cpus':8,'memory_mib':16384,'dcus':1})
   m.db.close()
