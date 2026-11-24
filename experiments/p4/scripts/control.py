"""Isolated native DP-GEN operations for the P4 full-iteration trial."""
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
if mode in ['train','plan_train']:d.run_train(0,j,m)
elif mode=='make_train':d.make_train(0,j,m)
elif mode in ['md','plan_md']:d.run_model_devi(0,j,m)
elif mode=='make_md':d.make_model_devi(0,j,m)
elif mode in ['fp','plan_fp']:d.run_fp(0,j,m)
elif mode=='make_fp':d.make_fp(0,j,m)
elif mode=='capture_plan_md':
 # Generate the native model-devi inputs exactly once while capturing the
 # DPDispatcher TaskSpecs.  A separate planning replay would consume a
 # second RNG stream and alter LAMMPS velocity seeds.
 with capture_tasks(d,0,'md') as specs:
  d.run_model_devi(0,j,m)
 Path('capture_md.json').write_text(json.dumps([asdict(t) for t in specs],indent=2))
elif mode.startswith('capture_'):
 stage=mode.split('_')[1]
 with capture_tasks(d,0,stage) as specs:
  if stage=='train': d.run_train(0,j,m)
  elif stage=='md': d.run_model_devi(0,j,m)
  else: d.run_fp(0,j,m)
 Path(mode+'.json').write_text(json.dumps([asdict(t) for t in specs],indent=2))
elif mode=='select':d.make_fp(0,j,m)
elif mode=='post_train':d.post_train(0,j,m)
elif mode=='post_fp':d.post_model_devi(0,j,m);d.post_fp(0,j)
if mode=='post_fp':
 for stage in range(4,9): d.record_iter('record.dpgen',0,stage)
if len(sys.argv)>4:
 with open(sys.argv[4],'wb') as f:pickle.dump((random.getstate(),np.random.get_state()),f)
Path('runtime_versions.json').write_text(json.dumps({'dpgen_source_sha256':hashlib.sha256(Path(inspect.getfile(d)).read_bytes()).hexdigest(),'python':sys.version},indent=2))
