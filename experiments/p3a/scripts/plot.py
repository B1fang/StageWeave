from pathlib import Path
import json,sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
r=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True)
rows=json.loads((r/'task_summary.json').read_text());rr=[t for t in rows if t['case']=='T3'];start=min(t['launch'] for t in rr)
fig,axes=plt.subplots(2,1,figsize=(13,8),gridspec_kw={'height_ratios':[3,1]},sharex=True)
ax=axes[0]
for i,t in enumerate(rr):
 ax.broken_barh([(t['launch']-start,t['finish']-t['launch'])],(i-.32,.64),facecolor='#dddddd')
 ax.broken_barh([(t['step_start']-start,t['step_end']-t['step_start'])],(i-.25,.5),facecolor='#a8bdce')
 ax.broken_barh([(t['compute_start']-start,t['compute_s'])],(i-.16,.32),facecolor='tab:blue' if '.md.' in t['task_id'] else 'tab:orange')
 ax.text(t['finish']-start+1,i,t['job_step'],fontsize=7,va='center')
ax.set_yticks(range(len(rr)),[t['task_id'].removeprefix('iter0.') for t in rr]);ax.grid(axis='x',alpha=.2)
ax.set_title('T3 independent Slurm steps: gray=task lifecycle, pale=step, color=compute')
events=[json.loads(l) for l in (r/'T3/lifecycle.jsonl').read_text().splitlines()]
graph=[e for e in events if e['kind']=='graph_snapshot']
for label,color in [('registered','tab:purple'),('succeeded','tab:green')]:
 y=[len(e['graph']['tasks']) if label=='registered' else sum(t[1]=='succeeded' for t in e['graph']['tasks']) for e in graph]
 axes[1].step([e['time']-start for e in graph],y,where='post',label=label,color=color)
axes[1].set_ylabel('Task count');axes[1].set_xlabel('Seconds since first task launch');axes[1].legend();axes[1].grid(alpha=.2)
fig.tight_layout()
for ext in ['png','svg']:fig.savefig(out/('p3a_task_timeline.'+ext),dpi=170,bbox_inches='tight')
