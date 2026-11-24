import os,sys,json
from pathlib import Path
import integration_b as b
ref=Path(os.environ['P3B_REFERENCE'])
assert (ref/'accepted.json').exists(), 'reference gate missing'
assert len(list((ref/'iter.000000/01.model_devi').glob('task.*')))==32
assert len(list((ref/'iter.000000/02.fp').glob('task.*')))==8
case=b.RUN/f"{os.environ['STRATEGY'].lower()}_{os.environ['REP']}"
b.prepare(case,b.SYSTEMS,b.TEMPS)
for task in (ref/'iter.000000/01.model_devi').glob('task.*'):
 assert (task/'input.lammps').read_bytes()==(case/'iter.000000/01.model_devi'/task.name/'input.lammps').read_bytes()
b.run_dynamic(case,b.SYSTEMS,True,Path(os.environ['P3B_ORDER']))
print(json.dumps({'passed':True,'strategy':os.environ['STRATEGY'],'repeat':os.environ['REP'],'case':str(case)}))
