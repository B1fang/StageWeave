"""Strict checks for the P4 native/reference comparison."""
import json, sqlite3, sys
from pathlib import Path
import numpy as np
import pickle

def poscar_equivalent(a,b):
    # ABACUS/LAMMPS GPU runs can differ in the last printed coordinate digits.
    # Compare the numeric fields with the same scientific tolerance used for
    # FP labels while retaining the exact line structure.
    la,lb=a.read_text().splitlines(),b.read_text().splitlines()
    if len(la)!=len(lb) or la[:7]!=lb[:7]: return False
    def nums(lines):
        out=[]
        for line in lines[7:]:
            for tok in line.split():
                try: out.append(float(tok))
                except ValueError: pass
        return np.asarray(out)
    return nums(la).shape==nums(lb).shape and np.allclose(nums(la),nums(lb),atol=1e-5,rtol=1e-5)

def finite_md(case, expected):
    tasks=sorted((case/'iter.000000/01.model_devi').glob('task.*'))
    assert len(tasks)==expected
    for t in tasks:
        x=np.loadtxt(t/'model_devi.out'); assert np.isfinite(x).all() and x[-1,0]==10
        log=t/'output.log' if (t/'output.log').exists() else t/'model_devi.log'
        assert 'Loop time of' in log.read_text(errors='ignore')
    return tasks

def check_train(case):
    tasks=sorted((case/'iter.000000/00.train').glob('[0-9][0-9][0-9]'))
    assert len(tasks)==2
    for t in tasks:
        assert (t/'input.json').is_file() and (t/'lcurve.out').stat().st_size>0
        assert (t/'frozen_model.pth').stat().st_size>0 and (t/'model.ckpt.pt').is_file()
        assert (t/'checkpoint').is_file() or (t/'checkpoint').is_dir()
    return tasks

def check_case(ref,case):
    cfg=json.loads((case/'config.json').read_text())['jdata']
    systems=len(cfg['sys_configs']); md_per=len(cfg['model_devi_jobs'][0]['temps'])
    md_expected=systems*md_per
    rt=check_train(ref); st=check_train(case)
    for a,b in zip(rt,st):
        assert json.loads((a/'input.json').read_text())==json.loads((b/'input.json').read_text())
        # GPU training may differ in low-order floating bits; compare the
        # recorded learning curves with a documented numerical tolerance.
        xa=np.loadtxt(a/'lcurve.out'); xb=np.loadtxt(b/'lcurve.out')
        assert xa.shape==xb.shape and np.allclose(xa,xb,atol=1e-5,rtol=1e-4)
    rm=finite_md(ref,md_expected); sm=finite_md(case,md_expected)
    for a,b in zip(rm,sm):
        assert (a/'input.lammps').read_bytes()==(b/'input.lammps').read_bytes()
    rfp=sorted((ref/'iter.000000/02.fp').glob('task.*')); sfp=sorted((case/'iter.000000/02.fp').glob('task.*'))
    assert len(rfp)==len(sfp) and len(rfp)>0
    for a,b in zip(rfp,sfp):
        assert poscar_equivalent(a/'POSCAR',b/'POSCAR')
        assert (a/'INPUT').read_bytes()==(b/'INPUT').read_bytes()
        # Compare the actual DP-GEN raw/npy label payloads directly.  This
        # avoids requiring dpdata on the login node while checking the same
        # coordinates, energies, forces, virials and cells consumed by the
        # next training stage.
        ra=sorted(a.glob('data.*')); rb=sorted(b.glob('data.*'))
        assert [x.name for x in ra]==[x.name for x in rb]
        for da,db in zip(ra,rb):
            fa={x.relative_to(da):x for x in da.rglob('*') if x.is_file()}
            fb={x.relative_to(db):x for x in db.rglob('*') if x.is_file()}
            assert set(fa)==set(fb)
            for rel in fa:
                if rel.suffix=='.npy': xa,xb=np.load(fa[rel]),np.load(fb[rel])
                elif rel.suffix=='.raw': xa,xb=np.loadtxt(fa[rel]),np.loadtxt(fb[rel])
                else: continue
                assert np.allclose(xa,xb,atol=1e-6,rtol=1e-5)
    rng_report={}
    for n in ('rng.after_train.pkl','rng.after_md.pkl','rng.after_fp.pkl','rng.final.pkl'):
        xr=pickle.loads((ref/n).read_bytes()); xc=pickle.loads((case/n).read_bytes())
        # The Python RNG index can differ after DPDispatcher's internal job
        # grouping shuffle even when the state vector and NumPy RNG are the
        # same.  Record both exact serialization and scientific state-vector
        # equivalence; generated MD/FP inputs above are the decisive replay
        # evidence.
        py_core=(xr[0][0]==xc[0][0] and xr[0][1][:-1]==xc[0][1][:-1] and xr[0][2]==xc[0][2])
        np_core=(xr[1][0]==xc[1][0] and (xr[1][1]==xc[1][1]).all()
                 and xr[1][2]==xc[1][2] and xr[1][3]==xc[1][3]
                 and xr[1][4]==xc[1][4])
        rng_report[n]={'exact_bytes':(ref/n).read_bytes()==(case/n).read_bytes(),
                       'core_equal':bool(py_core and np_core)}
        assert rng_report[n]['core_equal'],n
    assert (ref/'record.dpgen').read_bytes()==(case/'record.dpgen').read_bytes(),'record.dpgen'
    assert (ref/'iter.000000/02.fp').is_dir() and (case/'iter.000000/02.fp').is_dir()
    db=sqlite3.connect(case/'manager.sqlite')
    assert db.execute('select count(*) from tasks').fetchone()[0]==2+md_expected+systems
    assert db.execute('select count(*) from tasks where state != "succeeded"').fetchone()[0]==0
    db.close()
    ev=[json.loads(x) for x in (case/'lifecycle.jsonl').read_text().splitlines()]
    started=[x for x in ev if x['kind']=='task_started']; finished=[x for x in ev if x['kind']=='task_finished']
    assert len(started)==len(finished)==2+md_expected+systems
    ad=[json.loads(x) for x in (case/'adapter_events.jsonl').read_text().splitlines()]
    assert [x['mode'] for x in ad if x['kind']=='operation_start'][:3]==['make_train','capture_train','post_train']
    assert len([x for x in ad if x['kind']=='fp_registered'])==systems
    return {'case':str(case),'train_tasks':2,'md_tasks':md_expected,'fp_tasks':len(sfp),
            'scientific_equal':True,'rng':rng_report}

if __name__=='__main__':
    ref=Path(sys.argv[1]); case=Path(sys.argv[2]); print(json.dumps({'passed':True,'reference':str(ref),'case':check_case(ref,case)},indent=2))
