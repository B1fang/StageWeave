"""Standalone plots from measured timestamps; no synthetic utilization values."""
import json,sys,statistics
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from summarize_profiles import summarize
root=Path(__file__).resolve().parents[1];run=root/'results/run_1146607';out=root/'figures';out.mkdir(exist_ok=True)
remote='/public/home/scnethpc26111/stageweave_p2/run_1146607/'
def path(s):return run/str(s).removeprefix(remote)
def jl(p):return [json.loads(s) for s in p.read_text().splitlines() if s]
def save(fig,name):
 fig.savefig(out/(name+'.png'),dpi=170,bbox_inches='tight');fig.savefig(out/(name+'.svg'),bbox_inches='tight');plt.close(fig)
e1=json.loads((run/'e1_summary.json').read_text());kinds=['train','train_cpu','md','fp_cpu','fp_gpu128'];titles=['Train (DCU, Si16)','Train (CPU, Si16)','MD (DCU, Si16)','FP (CPU, Si32)','FP (DCU, Si128)']
fig,axes=plt.subplots(2,5,figsize=(19,6.4),sharex='col')
for col,(kind,title) in enumerate(zip(kinds,titles)):
 rr=[r for r in e1['profiles'] if r['kind']==kind];r=rr[0];d=path(r['path']);meta=json.loads((d/'metadata.json').read_text());start=meta['start'];cpu=jl(d/'resources.jsonl');ax=axes[0,col];ax.plot([x['time']-start for x in cpu],[x['cpu_cores'] for x in cpu],lw=.8,color='tab:blue',label='CPU cores');ax.set_ylim(0,4);ax.set_title(title);ax.set_ylabel('CPU core equivalents');ax.grid(alpha=.2)
 for row in range(2):axes[row,col].axvspan(r['compute_start']-start,r['compute_end']-start,color='tab:green',alpha=.12)
 cardmask=meta['env'].get('ROCR_VISIBLE_DEVICES');gpu=[]
 if cardmask:
  for x in jl(run/'results'/r['phase']/'gpu_timeseries.jsonl'):
   if not start<=x['time']<=meta['end']:continue
   try:cards=json.loads(x.get('stdout',''))
   except ValueError:continue
   card=cards.get('card'+cardmask,{})
   if 'HCU use (%)' in card:gpu.append((x['time']-start,float(card['HCU use (%)']),float(card['vram Total Used Memory (MiB)'])))
 if gpu:
  ax2=ax.twinx();ax2.plot([x[0] for x in gpu],[x[1] for x in gpu],lw=.8,color='tab:orange',label='DCU use');ax2.set_ylim(0,100);ax2.set_ylabel('DCU use (%)',color='tab:orange')
 else:ax.text(.03,.92,'No DCU allocated',transform=ax.transAxes,fontsize=8)
 ax=axes[1,col];ax.plot([x['time']-start for x in cpu],[x['rss_sum_bytes']/2**30 for x in cpu],lw=.8,color='tab:purple');ax.set_ylabel('Process-tree RSS sum (GiB)');ax.set_xlabel('Seconds since application start');ax.grid(alpha=.2)
 if gpu:
  ax2=ax.twinx();ax2.plot([x[0] for x in gpu],[x[2] for x in gpu],lw=.8,color='tab:red');ax2.set_ylabel('VRAM (MiB)',color='tab:red')
fig.suptitle('Measured resource traces: one independent run per task variant; green = compute interval',fontsize=13);fig.tight_layout();save(fig,'e1_resource_traces')
e2file=run/'results/004/e2_summary.json'
if e2file.exists():
 e2=json.loads(e2file.read_text());pairs=[]
 for r in e2['comparisons']:
  if r['pair'] not in pairs:pairs.append(r['pair'])
 fig,axes=plt.subplots(1,len(pairs),figsize=(12,4),squeeze=False)
 for ax,pair in zip(axes[0],pairs):
  rr=[r for r in e2['comparisons'] if r['pair']==pair];a=[r['serial_e2e_s'] for r in rr];b=[r['colocate_e2e_s'] for r in rr]
  ax.bar(['Serial','Co-location'],[statistics.mean(a),statistics.mean(b)],yerr=[statistics.stdev(a),statistics.stdev(b)],capsize=4,color=['#778899','#3274a1']);ax.set_ylabel('Pair end-to-end seconds');ax.set_title(' + '.join(pair));ax.text(.5,.95,f"n={len(rr)}, mean speedup={statistics.mean(r['e2e_speedup'] for r in rr):.2f}x",ha='center',transform=ax.transAxes,fontsize=9);ax.grid(axis='y',alpha=.2)
 fig.tight_layout();save(fig,'e2_pair_makespan')
 fig,axes=plt.subplots(len(pairs),1,figsize=(13,3.3*len(pairs)),squeeze=False)
 for ax,pair in zip(axes[:,0],pairs):
  for mode,offset in [('serial',0),('colocate',3)]:
   r=next(x for x in e2['runs'] if x['pair']==pair and x['rep']==1 and x['scheduling']==mode)
   for i,k in enumerate(pair):
    t=path(next(t['path'] for t in r['tasks'] if t['kind']==k));m=json.loads((t/'metadata.json').read_text());p=r['profile'][k];y=offset+i
    ax.broken_barh([(m['start']-r['start'],m['wall_s'])],(y-.32,.64),facecolor='#d9d9d9');ax.broken_barh([(p['compute_start']-r['start'],p['compute_s'])],(y-.19,.38),facecolor=['tab:blue','tab:orange'][i])
  ax.set_yticks([0,1,3,4],['Serial '+pair[0],'Serial '+pair[1],'Co '+pair[0],'Co '+pair[1]]);ax.set_xlabel('Seconds since pair launch');ax.set_title(' + '.join(pair)+' (rep 1): gray=application, color=compute');ax.grid(axis='x',alpha=.2)
 fig.tight_layout();save(fig,'e2_execution_timelines')
e3base=run/'results/011' if (run/'results/011/e3_correctness.json').exists() else run/'results/005'
if (e3base/'e3_execution.json').exists():
 fig,axes=plt.subplots(2,1,figsize=(13,6),sharex=True)
 for ax,mode in zip(axes,['native_barrier','ready_system']):
  data=next(r for r in json.loads((e3base/'e3_execution.json').read_text()) if r['mode']==mode);case=e3base/mode
  for i,(stage,task) in enumerate([('01.model_devi','task.000.000000'),('01.model_devi','task.001.000000'),('02.fp','task.000.000000'),('02.fp','task.001.000000')]):
   d=case/'iter.000000'/stage/task;m=json.loads((d/'metadata.json').read_text());p=summarize(d,e3base/'gpu_timeseries.jsonl')
   ax.broken_barh([(m['start']-data['start'],m['wall_s'])],(i-.32,.64),facecolor='#ddd');ax.broken_barh([(p['compute_start']-data['start'],p['compute_s'])],(i-.19,.38),facecolor='tab:blue' if stage.startswith('01') else 'tab:orange')
  ax.set_yticks(range(4),['MD sys0','MD sys1','FP sys0','FP sys1']);ax.set_title(mode+' (gray=application, color=compute)');ax.grid(axis='x',alpha=.2)
 axes[-1].set_xlabel('Seconds since subworkflow launch');fig.tight_layout();save(fig,'e3_execution_timelines' if e3base.name=='011' else 'e3_first_attempt_timelines')
