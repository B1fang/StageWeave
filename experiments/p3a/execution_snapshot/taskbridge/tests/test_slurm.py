import tempfile,unittest
from pathlib import Path
from taskbridge.core import DependencyManager,TaskSpec
from taskbridge.slurm import Resources,FIFOScheduler,contract_copy

class RuntimeTests(unittest.TestCase):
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
