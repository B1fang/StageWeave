"""Summarize retained remote artifacts for the three tie-fix regressions."""
import json, sys
from pathlib import Path


def load_lines(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def summary(case):
    manifests=[]
    for p in case.glob('runtime/**/transfer.json'):
        try:
            x=json.loads(p.read_text())
            if x.get('task_id'): manifests.append(x)
        except Exception:
            pass
    md={}; fp={}
    for x in manifests:
        target=md if '.md.' in x['task_id'] else fp
        target[x['task_id']]=x
    adapter=load_lines(case/'adapter_events.jsonl')
    reg={e['system']:e['time'] for e in adapter if e['kind']=='fp_registered'}
    systems={}
    for sid in range(8):
        members=[x for k,x in md.items() if f'.md.task.{sid:03d}.' in k]
        fpt=fp.get(f'iter0.fp.task.{sid:03d}.000000')
        systems[str(sid)]={
            'last_md_completed':max(x.get('ended',0) for x in members),
            'fp_registered':reg.get(sid),
            'fp_started':fpt.get('started') if fpt else None,
            'fp_ended':fpt.get('ended') if fpt else None,
        }
    times=[x.get('started') for x in manifests if x.get('started') is not None]
    ends=[x.get('ended') for x in manifests if x.get('ended') is not None]
    epochs=load_lines(case/'lifecycle.jsonl')
    first=next(x for x in epochs if x.get('kind')=='scheduling_epoch')
    eta=load_lines(case/'eta_errors.jsonl')
    return {'case':str(case),'task_count':len(manifests),'makespan_task_span_s':max(ends)-min(times),
            'epochs':sum(x.get('kind')=='scheduling_epoch' for x in epochs),
            'first_selected':first['selected'],'systems':systems,
            'eta_mape':sum(x['abs_pct_error'] for x in eta)/len(eta),
            'cold_start':sum(bool(x['cold_start']) for x in eta)}


if __name__=='__main__':
    out=[summary(Path(x)) for x in sys.argv[1:]]
    print(json.dumps(out,indent=2))
