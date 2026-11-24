#!/usr/bin/env python3
from __future__ import annotations
import json, math, os, re, time
from pathlib import Path
from taskbridge.core import DependencyManager, TaskSpec
from taskbridge.multinode import AllocationResources, MultiNodeSlurmRuntime, NodeAwareScheduler, NodeResourceManager, PlacementRequest
from taskbridge.slurm import Resources

LMP = Path('/public/home/scnethpc26111/lammps-bw-20261015/build/lmp')
BASELINE = Path('/public/home/scnethpc26111/stageweave_p5/results/p5d_1197960/task/data.final')

def write_input(case):
    (case/'task'/'in.lammps').write_text('''
clear
units lj
dimension 3
boundary p p p
atom_style atomic
lattice sc 0.8
region box block 0 4 0 4 0 4
create_box 1 box
create_atoms 1 box
mass 1 1.0
velocity all create 1.0 87287 mom yes rot no
pair_style lj/cut 2.5
pair_coeff * * 1.0 1.0 2.5
neighbor 0.3 bin
neigh_modify delay 0 every 1 check yes
thermo 10
thermo_style custom step atoms temp pe etotal
fix int all nve
run 20
write_data data.final
'''.lstrip())

def floats(text):
    return [float(x) for x in re.findall(r'(?<![A-Za-z])[+-]?(?:\d+\.?(?:\d*)?|\.\d+)(?:[eE][+-]?\d+)?', text)]

def validate(task, case, nodes):
    work=Path(task.cwd)
    log=work/'p5d.log'; out=work/'data.final'
    rank_files=sorted(work.glob('rank_*.txt'))
    mapping={}
    for p in rank_files:
        line=p.read_text().strip()
        m=re.match(r'rank=(\d+) local=(\d+) host=(\S+)',line)
        if not m: return False
        mapping[int(m.group(1))]={'local_id':int(m.group(2)),'hostname':m.group(3)}
    (case/'rank_mapping.json').write_text(json.dumps(mapping,indent=2,sort_keys=True))
    if set(mapping) != {0,1,2,3} or set(v['hostname'] for v in mapping.values()) != set(nodes): return False
    counts={n:sum(v['hostname']==n for v in mapping.values()) for n in nodes}
    (case/'rank_counts.json').write_text(json.dumps(counts,indent=2,sort_keys=True))
    if sorted(counts.values()) != [1,3]: return False
    if not log.is_file() or 'Loop time of' not in log.read_text(errors='ignore'): return False
    if not out.is_file(): return False
    if BASELINE.exists():
        a,b=floats(out.read_text()),floats(BASELINE.read_text())
        if len(a)!=len(b) or any(not math.isclose(x,y,rel_tol=1e-8,abs_tol=1e-8) for x,y in zip(a,b)):
            return False
    return True

def main():
    case=Path(os.environ['P5_CASE']).resolve(); case.mkdir(parents=True,exist_ok=True)
    write_input(case)
    allocation=AllocationResources.from_environment()
    (case/'allocation_resources.json').write_text(json.dumps(allocation.as_dict(),indent=2,sort_keys=True))
    if len(allocation.nodes)!=2: raise RuntimeError(f'need 2 nodes: {allocation.nodes}')
    nodes=[n.name for n in allocation.nodes]
    manager=DependencyManager(case/'manager.sqlite')
    runtime=MultiNodeSlurmRuntime(case/'runtime',os.environ['SLURM_JOB_ID'])
    ledger=NodeResourceManager(allocation)
    occupiers=[]
    # Leave exactly 2 CPU on node A and 6 CPU on node B.
    for idx,(node,cpus) in enumerate(zip(nodes,[6,2])):
        task=TaskSpec(f'nonuniform.occupier.{idx}','nonuniform.occupiers','sleep 12',str(case/'task'),f'occ{idx}.out',f'occ{idx}.err',{})
        placement=ledger.reserve_fixed(task.id,{node:Resources(cpus,8192,0)},PlacementRequest(1,Resources(cpus,8192,0),ranks_per_node=1,cpus_per_rank=1,launcher='shell'))
        occupiers.append((task,runtime.launch(task,1,placement),placement))
    task=TaskSpec(
        'nonuniform.mpi.lammps','nonuniform.mpi',
        f'printf "rank=%s local=%s host=%s\\n" "$SLURM_PROCID" "$SLURM_LOCALID" "$(hostname)" > "rank_${{SLURM_PROCID}}.txt"; {LMP} -in in.lammps -log p5d.log',
        str(case/'task'),'p5d.stdout','p5d.stderr',
        {'work_base':str(case/'task'),'forward_common_files':[],'forward_files':['in.lammps'],'backward_files':['p5d.log','data.final','rank_*.txt']},
        nodes=0,ranks_per_node=1,cpus_per_rank=2,memory_per_node_mib=8192,dcus_per_node=0,
        launcher='srun',distributed=True,auto_nodes=True,total_cpus=8,total_memory_mib=16384,total_dcus=0,total_ranks=4)
    manager.submit_task(task); manager.seal_scope(task.scope)
    scheduler=NodeAwareScheduler(manager,runtime,ledger,lambda _: None,lambda t: validate(t,case,nodes),case/'lifecycle.jsonl')
    scheduler.tick()
    if list(scheduler.active)!=[task.id]: raise RuntimeError('nonuniform task not launched')
    handle=scheduler.active[task.id]
    manifest=handle['manifest']
    (case/'launch_manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True))
    shares=manifest['placement']['resources_by_node']
    if [shares[n]['cpus'] for n in nodes] != [2,6]: raise RuntimeError(f'wrong shares: {shares}')
    while scheduler.active:
        time.sleep(.25); scheduler.tick()
    for occ,h,p in occupiers:
        while True:
            result=runtime.collect(h,lambda _: True)
            if result is not None:
                if result!=(0,True): raise RuntimeError(f'occupier failed: {occ.id}')
                ledger.release(occ.id); break
            time.sleep(.25)
    state=manager.db.execute('SELECT state FROM tasks WHERE id=?',(task.id,)).fetchone()
    result={'passed':state==('succeeded',),'allocation_id':allocation.allocation_id,'nodes':nodes,'placement':manifest['placement'],'state':state[0],'ledger':ledger.snapshot()}
    (case/'nonuniform_result.json').write_text(json.dumps(result,indent=2,sort_keys=True))
    manager.db.close()
    if not result['passed']: raise SystemExit(1)

if __name__=='__main__': main()
