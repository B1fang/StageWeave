"""Isolated DP-GEN scientific operations; no Manager/Scheduler policy here."""
import importlib,inspect,json,os,pickle,random,sys,hashlib
from pathlib import Path
from dataclasses import asdict
import numpy as np
import dpgen.generator.run as d
from taskbridge.dpgen import capture_tasks,check_version
mode=sys.argv[1];config=json.loads(Path(sys.argv[2]).read_text());j=config['jdata'];m=d.convert_mdata(config['mdata'])
check_version(d,importlib.import_module('dpdispatcher.submission'))
with open(sys.argv[3],'rb') as f:r,n=pickle.load(f)
random.setstate(r);np.random.set_state(n)
if mode.startswith('plan_'):
 original=d.make_submission
 def plan(*args,**kwargs):
  sub=original(*args,**kwargs)
  def grouping_only():
   sub.generate_jobs()
   Path(mode+'_grouping.json').write_text(json.dumps({'tasks':kwargs['run_tasks'],'groups':len(sub.belonging_jobs),'numerical_execution':False},indent=2))
  sub.run_submission=grouping_only
  return sub
 d.make_submission=plan
if mode in ['md','plan_md']:d.run_model_devi(0,j,m)
elif mode in ['fp','plan_fp']:d.run_fp(0,j,m)
elif mode.startswith('capture_'):
 stage=mode.split('_')[1]
 with capture_tasks(d,0,stage) as specs:
  if stage=='md': d.run_model_devi(0,j,m)
  else:d.run_fp(0,j,m)
 Path(mode+'.json').write_text(json.dumps([asdict(t) for t in specs],indent=2))
elif mode=='select':d.make_fp(0,j,m)
elif mode=='finalize':
 d.post_model_devi(0,j,m);d.post_fp(0,j)
 order_path=os.environ.get('P3_TRAINING_ORDER')
 original_glob=d.glob.glob;enumerations=[]
 if order_path:
  order=json.loads(Path(order_path).read_text())
  def ordered_glob(pattern,*args,**kwargs):
   values=original_glob(pattern,*args,**kwargs)
   if str(pattern)=='iter.000000/02.fp/data.*':
    assert set(Path(p).name for p in values)==set(order)
    values=sorted(values,key=lambda p:order.index(Path(p).name));enumerations.append(values)
   return values
  d.glob.glob=ordered_glob
 try:d.make_train(1,j,m)
 finally:d.glob.glob=original_glob
 Path('training_dataset_order.json').write_text(json.dumps(enumerations,indent=2))
 for stage in range(4,9):d.record_iter('record.dpgen',0,stage)
 d.record_iter('record.dpgen',1,0)
else:raise ValueError(mode)
if len(sys.argv)>4:
 with open(sys.argv[4],'wb') as f:pickle.dump((random.getstate(),np.random.get_state()),f)
Path('runtime_versions.json').write_text(json.dumps({'dpgen_source_sha256':hashlib.sha256(Path(inspect.getfile(d)).read_bytes()).hexdigest(),'python':sys.version},indent=2))
