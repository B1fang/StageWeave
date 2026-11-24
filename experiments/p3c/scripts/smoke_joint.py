import json,os,time,shutil
from pathlib import Path
from taskbridge.core import DependencyManager,TaskSpec
from taskbridge.dynamic import DynamicGraph
from taskbridge.slurm import SlurmRuntime,Resources
from taskbridge.rulebased import JointScheduler,EMAPredictor
ROOT=Path(os.environ['P3_ROOT']); base=Path(os.environ['P3A5_RUN'])/'T2'; case=Path(os.environ['P3C_RUN'])/'smoke_joint';case.mkdir(parents=True,exist_ok=True)
specs=[TaskSpec(**x) for x in json.loads((base/'capture_md.json').read_text())]
# Reuse native scientific Task contracts/inputs; each task is real DP-GEN LAMMPS MD.
m=DependencyManager(case/'manager.sqlite');g=DynamicGraph(m)
for t in specs:m.submit_task(t)
m.seal_scope('iter0.md.system0');g.declare_future_scope('iter0.fp.system0',['iter0.md.system0'],'fp')
p=EMAPredictor(Path(os.environ['P3B_HISTORY']),case/'eta_errors.jsonl')
rt=SlurmRuntime(case/'runtime',os.environ['SLURM_JOB_ID'],os.environ['SLURMD_NODENAME'],ROOT/'scripts/step_launch.sh')
def valid(t):
 q=Path(t.cwd);return (q/'model_devi.out').exists() and 'Loop time of' in (q/'output.log').read_text(errors='ignore')
s=JointScheduler(m,rt,Resources(8,16384,2),lambda t:Resources(4,8192,1),valid,case/'lifecycle.jsonl',predictor=p,graph=g)
while m.ready_tasks() or s.active:
 s.tick();time.sleep(.25)
assert all(r[0]=='succeeded' for r in m.db.execute('select state from tasks'))
g.refresh();print(json.dumps({'passed':True,'tasks':len(specs),'epochs':s.epoch,'snapshot':g.snapshot()},indent=2))
