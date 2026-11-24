"""Strict scientific and scheduler verification for the ResourcePacking fix."""
import json, sqlite3, sys
from pathlib import Path
import numpy as np
import dpdata


def check_case(ref, case):
    ref_md=sorted((ref/'iter.000000/01.model_devi').glob('task.*'))
    ref_fp=sorted((ref/'iter.000000/02.fp').glob('task.*'))
    md=sorted((case/'iter.000000/01.model_devi').glob('task.*'))
    fp=sorted((case/'iter.000000/02.fp').glob('task.*'))
    assert len(ref_md)==len(md)==32 and len(ref_fp)==len(fp)==8
    for a,b in zip(ref_md,md):
        assert (a/'input.lammps').read_bytes()==(b/'input.lammps').read_bytes()
        assert np.allclose(np.loadtxt(a/'model_devi.out'),np.loadtxt(b/'model_devi.out'),atol=1e-8,rtol=1e-7)
    for a,b in zip(ref_fp,fp):
        for n in ('POSCAR','INPUT'): assert (a/n).read_bytes()==(b/n).read_bytes()
        x=dpdata.LabeledSystem(str(a),fmt='abacus/scf'); y=dpdata.LabeledSystem(str(b),fmt='abacus/scf')
        for k in ('coords','cells','energies','forces','virials'):
            assert np.allclose(x.data[k],y.data[k],atol=1e-6,rtol=1e-7)
    for n in ('rng.after_md.pkl','rng.after_selection.pkl','rng.after_fp.pkl','rng.final.pkl','record.dpgen'):
        assert (ref/n).read_bytes()==(case/n).read_bytes(), n
    for i in range(2):
        n=f'iter.000001/00.train/{i:03d}/input.json'
        assert json.loads((ref/n).read_text())==json.loads((case/n).read_text()), n
    db=sqlite3.connect(case/'manager.sqlite')
    assert db.execute('select count(*) from tasks').fetchone()[0]==40
    assert db.execute('select count(*) from tasks where state != "succeeded"').fetchone()[0]==0
    db.close()
    events=[json.loads(x) for x in (case/'lifecycle.jsonl').read_text().splitlines()]
    epochs=[e for e in events if e.get('kind')=='scheduling_epoch']
    assert any(e.get('selected')==['iter0.md.task.000.000000','iter0.md.task.000.000001'] for e in epochs)
    ad=[json.loads(x) for x in (case/'adapter_events.jsonl').read_text().splitlines()]
    assert len([e for e in ad if e['kind']=='fp_registered'])==8
    return {'case':str(case),'tasks':40,'epochs':len(epochs),'scientific_equal':True}


def main(ref, *cases):
    result={'passed':True,'reference':str(ref),'cases':[check_case(ref,Path(c)) for c in cases]}
    print(json.dumps(result,indent=2))


if __name__=='__main__': main(Path(sys.argv[1]),*sys.argv[2:])
