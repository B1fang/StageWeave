#!/usr/bin/env python3
"""Offline timing decomposition for the saved P4 8x4 experiment."""
import json
from pathlib import Path
import sys

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[1] / 'results' / 'run_1170724'

def events(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

def operations(case):
    files=[case/'adapter_events.jsonl']+sorted((case/'system_views').glob('*/adapter_events.jsonl'))
    active={}; result=[]
    for path in files:
        for e in events(path):
            if e['kind']=='operation_start': active[(path,e['mode'])]=e['time']
            elif e['kind']=='operation_complete':
                key=(path,e['mode'])
                if key in active: result.append({'mode':e['mode'],'start':active.pop(key),'end':e['time'],'seconds':0})
    # Fill duration without relying on the intentionally simple event pass above.
    for x in result: x['seconds']=x['end']-x['start']
    return result

def lifecycle(case):
    p=case/'lifecycle.jsonl'
    if not p.exists(): return {}
    ev=events(p); starts={}; out={}
    for e in ev:
        if e['kind']=='task_started': starts[e['task_id']]=e
        elif e['kind']=='task_finished' and e['task_id'] in starts:
            s=starts[e['task_id']]; out[e['task_id']]={'start':s['time'],'end':e['time'],'seconds':e['time']-s['time']}
    return out

def merge(intervals):
    out=[]
    for s,e in sorted(intervals):
        if out and s<=out[-1][1]: out[-1]=(out[-1][0],max(out[-1][1],e))
        else: out.append((s,e))
    return out

def overlap(a,b):
    return sum(max(0,min(e,y)-max(s,x)) for s,e in a for x,y in b)

def main():
    native=ROOT/'native_reference'; stage=ROOT/'stageweave'
    nops=operations(native); sops=operations(stage)
    nt=lifecycle(native); st=lifecycle(stage)
    def op_span(ops):
        return {'first':min(x['start'] for x in ops),'last':max(x['end'] for x in ops),
                'makespan_s':max(x['end'] for x in ops)-min(x['start'] for x in ops),
                'sum_s':sum(x['seconds'] for x in ops),
                'by_mode':{m:sum(x['seconds'] for x in ops if x['mode']==m) for m in sorted({x['mode'] for x in ops})}}
    out={'experiment':'1170724','native':op_span(nops),'stageweave':op_span(sops)}
    task_groups={}
    for name,tasks in [('train',[k for k in st if '.train.' in k]),('md',[k for k in st if '.md.' in k]),('fp',[k for k in st if '.fp.' in k])]:
        its=[(st[k]['start'],st[k]['end']) for k in tasks]; merged=merge(its)
        task_groups[name]={'count':len(tasks),'sum_task_s':sum(st[k]['seconds'] for k in tasks),
                           'critical_span_s':sum(e-s for s,e in merged),'first':min(s for s,e in its),'last':max(e for s,e in its)}
    out['stageweave']['task_groups']=task_groups
    all_union=merge([(x['start'],x['end']) for x in st.values()])
    out['stageweave']['task_union_s']=sum(e-s for s,e in all_union)
    out['stageweave']['idle_outside_task_union_s']=out['stageweave']['makespan_s']-out['stageweave']['task_union_s']
    out['stageweave']['md_fp_overlap_s']=overlap(merge([(st[k]['start'],st[k]['end']) for k in st if '.md.' in k]),merge([(st[k]['start'],st[k]['end']) for k in st if '.fp.' in k]))
    # FP release/start waits from adapter and lifecycle events.
    ae=events(stage/'adapter_events.jsonl'); regs={e['system']:e['time'] for e in ae if e['kind']=='fp_registered'}
    fpstarts={int(k.split('.')[3]):v['start'] for k,v in st.items() if '.fp.' in k}
    out['stageweave']['fp_release_wait_s']={str(s):fpstarts[s]-regs[s] for s in sorted(regs) if s in fpstarts}
    out['stageweave']['control_overhead_sum_s']=sum(x['seconds'] for x in sops)
    out['native']['control_overhead_sum_s']=sum(x['seconds'] for x in nops if x['mode'] in {'make_train','post_train','make_md','make_fp','post_fp'})
    (ROOT/'P4_1170724_METRICS.json').write_text(json.dumps(out,indent=2,sort_keys=True))
    lines=['# P4 1170724 timing decomposition','',f'Input: `{ROOT}`','', '| Backend | Makespan (s) | Control sum (s) | Train/MD/FP (s) |', '|---|---:|---:|---|']
    for k in ('native','stageweave'):
        b=out[k]['by_mode']; phases=' / '.join(f"{b.get(x,0):.3f}" for x in ('train','md','fp')) if k=='native' else 'Task critical spans below'
        lines.append(f"| {k} | {out[k]['makespan_s']:.3f} | {out[k]['control_overhead_sum_s']:.3f} | {phases} |")
    lines += ['', '## StageWeave Task groups','', '| Stage | Count | Task sum (s) | Critical span (s) |', '|---|---:|---:|---:|']
    for k,v in task_groups.items(): lines.append(f"| {k} | {v['count']} | {v['sum_task_s']:.3f} | {v['critical_span_s']:.3f} |")
    lines += ['',f"Task-union time: **{out['stageweave']['task_union_s']:.3f} s**",f"Time outside any running Task: **{out['stageweave']['idle_outside_task_union_s']:.3f} s**",f"MD/FP actual overlap: **{out['stageweave']['md_fp_overlap_s']:.3f} s**",'', 'FP release-to-start waits:']
    lines += [f'- System {s}: {x:.3f} s' for s,x in out['stageweave']['fp_release_wait_s'].items()]
    lines += ['', 'Native phase spans include the DPDispatcher submission/poll/transfer path inside `run_*`; StageWeave Task spans include Job Step launch/collection and validation, while Adapter operation time is reported separately. The native and StageWeave measurements come from one expansion run each; they are descriptive, not a statistically repeated performance claim.']
    (ROOT/'P4_1170724_METRICS.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(out,indent=2))

if __name__=='__main__': main()
