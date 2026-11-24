"""Stock DP-GEN functions, with explicit scientific/control RNG checkpointing.
plan_* generates only the original full-submission grouping to preserve the
stock DPDispatcher global-RNG side effect; it NEVER produces numerical results.
All MD/FP results still come from real applications.
"""
import os,sys,json,pickle,random,hashlib,inspect,importlib,importlib.metadata
from pathlib import Path
import numpy as np
import dpgen.generator.run as d
mode=sys.argv[1];config=json.loads(Path(sys.argv[2]).read_text());j=config['jdata'];m=d.convert_mdata(config['mdata'])
with open(sys.argv[3],'rb') as f:r,n=pickle.load(f)
random.setstate(r);np.random.set_state(n)
if mode.startswith('plan_'):
 original=d.make_submission
 def make_plan(*args,**kwargs):
  sub=original(*args,**kwargs)
  def grouping_only(**unused):
   sub.generate_jobs()
   Path(mode+'_grouping.json').write_text(json.dumps({'numerical_execution':False,'tasks':kwargs.get('run_tasks'),'group_count':len(sub.belonging_jobs)},indent=2))
  sub.run_submission=grouping_only
  return sub
 d.make_submission=make_plan
if mode in ['md','plan_md']:d.run_model_devi(0,j,m)
elif mode in ['fp','plan_fp']:d.run_fp(0,j,m)
elif mode=='select':d.make_fp(0,j,m)
elif mode=='finalize':
 d.post_model_devi(0,j,m);d.post_fp(0,j)
 # Deterministic dataset enumeration is a shared control-plane correction in
 # BOTH modes. It matches the captured original native input exactly here.
 original_glob=d.glob.glob;enumerations=[]
 def ordered_training_data(pattern,*args,**kwargs):
  result=original_glob(pattern,*args,**kwargs)
  if str(pattern)=='iter.000000/02.fp/data.*':
   result=sorted(result);enumerations.append({'pattern':str(pattern),'ordered_datasets':result})
  return result
 d.glob.glob=ordered_training_data
 try:d.make_train(1,j,m)
 finally:d.glob.glob=original_glob
 assert enumerations and all(e['ordered_datasets']==['iter.000000/02.fp/data.000','iter.000000/02.fp/data.001'] for e in enumerations),enumerations
 Path('training_dataset_order.json').write_text(json.dumps(enumerations,indent=2))
 for stage in range(4,9):d.record_iter('record.dpgen',0,stage)
 d.record_iter('record.dpgen',1,0)
else:raise ValueError(mode)
if len(sys.argv)>4:
 with open(sys.argv[4],'wb') as f:pickle.dump((random.getstate(),np.random.get_state()),f)
dispatcher_source=Path(inspect.getfile(importlib.import_module('dpdispatcher.submission')))
Path('dpgen_runtime_source.json').write_text(json.dumps({'file':inspect.getfile(d),'sha256':hashlib.sha256(Path(inspect.getfile(d)).read_bytes()).hexdigest(),'dpdispatcher_file':str(dispatcher_source),'dpdispatcher_sha256':hashlib.sha256(dispatcher_source.read_bytes()).hexdigest(),'versions':{k:importlib.metadata.version(k) for k in ['dpgen','dpdispatcher','numpy']},'python':sys.version},indent=2))
