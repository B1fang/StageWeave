"""Isolated native DP-GEN operations for the P4 full-iteration trial."""
import importlib,inspect,json,os,pickle,random,sys,hashlib
from pathlib import Path
from dataclasses import asdict
import numpy as np
import dpgen.generator.run as d
from taskbridge.dpgen import capture_tasks,check_version
from taskbridge.dpgen_rng import bind_dpgen_scientific_rng
from taskbridge.scientific_rng import ScientificRNGProvider
mode=sys.argv[1];config=json.loads(Path(sys.argv[2]).read_text());j=config['jdata'];m=d.convert_mdata(config['mdata'])
iteration=int(config.get('iteration', 0))
master_seed=config.get('scientific_rng',{}).get('master_seed', 20261119)
provider=ScientificRNGProvider(master_seed)
check_version(d,importlib.import_module('dpdispatcher.submission'))
with open(sys.argv[3],'rb') as f:r,n=pickle.load(f)
random.setstate(r);np.random.set_state(n)

def scientific_call(stage, function, *args, system_id=None):
 """Run one DP-GEN scientific generation boundary on an adapter stream."""
 logical_ids=(iteration,stage) if system_id is None else (iteration,stage,system_id)
 with Path('scientific_rng.jsonl').open('a') as log:
  log.write(json.dumps({'master_seed':master_seed,'logical_ids':logical_ids,
                        'derived_seed':provider.derive_seed(*logical_ids)},
                       sort_keys=True)+'\n')
 with bind_dpgen_scientific_rng(
   provider, iteration, stage, system_id=system_id,
   numpy_rng=provider.get_numpy_rng(*logical_ids)
 ):
  return function(*args)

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
if mode in ['train','plan_train']:scientific_call('train',d.run_train,iteration,j,m)
elif mode=='make_train':scientific_call('train',d.make_train,iteration,j,m)
elif mode in ['md','plan_md']:scientific_call('md',d.run_model_devi,iteration,j,m)
elif mode=='make_md':scientific_call('md',d.make_model_devi,iteration,j,m)
elif mode in ['fp','plan_fp']:d.run_fp(iteration,j,m)
elif mode=='make_fp':
 scientific_call('select',d.make_fp,iteration,j,m)
elif mode=='capture_plan_md':
 # Generate the native model-devi inputs exactly once while capturing the
 # DPDispatcher TaskSpecs.  A separate planning replay would consume a
 # second RNG stream and alter LAMMPS velocity seeds.
 with capture_tasks(d,iteration,'md') as specs:
  scientific_call('md',d.run_model_devi,iteration,j,m)
 Path('capture_md.json').write_text(json.dumps([asdict(t) for t in specs],indent=2))
elif mode.startswith('capture_'):
 stage=mode.split('_')[1]
 with capture_tasks(d,iteration,stage) as specs:
  if stage=='train': scientific_call('train',d.run_train,iteration,j,m)
  elif stage=='md': scientific_call('md',d.run_model_devi,iteration,j,m)
  else: scientific_call('fp',d.run_fp,iteration,j,m)
 Path(mode+'.json').write_text(json.dumps([asdict(t) for t in specs],indent=2))
elif mode=='select':
 system_id=int(Path.cwd().name) if Path.cwd().name.isdigit() else None
 scientific_call('select',d.make_fp,iteration,j,m,system_id=system_id)
elif mode=='post_train':d.post_train(iteration,j,m)
elif mode=='post_fp':d.post_model_devi(iteration,j,m);d.post_fp(iteration,j)
if mode=='post_fp':
 for stage in range(4,9): d.record_iter('record.dpgen',iteration,stage)
if len(sys.argv)>4:
 with open(sys.argv[4],'wb') as f:pickle.dump((random.getstate(),np.random.get_state()),f)
Path('runtime_versions.json').write_text(json.dumps({'dpgen_source_sha256':hashlib.sha256(Path(inspect.getfile(d)).read_bytes()).hexdigest(),'python':sys.version},indent=2))
