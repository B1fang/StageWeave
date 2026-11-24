"""Single-node FIFO execution, with explicit DPDispatcher shared-filesystem staging."""
from dataclasses import dataclass, asdict
import glob
import json
import os
from pathlib import Path
import shutil
import subprocess
import time


@dataclass(frozen=True)
class Resources:
    cpus: int
    memory_mib: int
    dcus: int

    def fits(self, free):
        return all(0 <= a <= b for a,b in zip(asdict(self).values(),asdict(free).values()))


def copy_item(source, target):
    source, target = Path(source), Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir(): shutil.copytree(source,target,dirs_exist_ok=True,symlinks=False)
    else: shutil.copy2(source,target,follow_symlinks=True)


def contract_copy(source, target, patterns):
    """Strict for this supported contract: every entry must match; no path traversal."""
    records=[]
    source, target = Path(source),Path(target)
    for pattern in patterns:
        if Path(pattern).is_absolute() or '..' in Path(pattern).parts:
            raise ValueError('unsupported file pattern: '+pattern)
        matches=sorted(glob.glob(str(source/pattern)))
        if not matches: raise FileNotFoundError(str(source/pattern))
        for match in matches:
            rel=Path(match).relative_to(source)
            copy_item(match,target/rel)
            records.append(str(rel))
    return records


class SlurmRuntime:
    def __init__(self, root, job_id, node, launcher):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.job_id=str(job_id);self.node=node;self.launcher=str(Path(launcher).resolve())
        if str(os.environ.get('SLURM_JOB_ID'))!=self.job_id:
            raise RuntimeError('runtime must execute inside the target allocation')

    def launch(self, task, attempt, resources):
        if resources.cpus <= 0 or resources.memory_mib <= 0 or resources.dcus < 0: raise ValueError("invalid task resources")
        start=time.time()
        directory=self.root/task.id/str(attempt);directory.mkdir(parents=True,exist_ok=False)
        stage=directory/'stage';stage.mkdir()
        work=stage/Path(task.cwd).name;work.mkdir()
        common=contract_copy(task.contract['work_base'],stage,task.contract['forward_common_files'])
        forward=contract_copy(task.cwd,work,task.contract['forward_files'])
        # Native restart branches, logs and file lists stay intact. Commands must
        # use a container-inside payload, never the old srun-bearing E3 wrappers.
        if 'e3_md_step.sh' in task.command or 'e3_fp_step.sh' in task.command:
            raise ValueError('nested srun wrapper rejected')
        spec={'task_id':task.id,'attempt':attempt,'command':task.command,'cwd':str(work),
              'outlog':task.outlog,'errlog':task.errlog,'resources':asdict(resources),
              'host_metadata':str(directory/'step.json')}
        (directory/'step_spec.json').write_text(json.dumps(spec,indent=2))
        cmd=['srun','--jobid='+self.job_id,'--exclusive','--exact','--mpi=none',
             '--nodes=1','--ntasks=1','--cpus-per-task='+str(resources.cpus),
             '--mem='+str(resources.memory_mib)+'M','--gres='+('dcu:'+str(resources.dcus) if resources.dcus else 'none'),
             '--cpu-bind=cores','--nodelist='+self.node,'bash',self.launcher,str(directory/'step_spec.json')]
        log=(directory/'srun.log').open('w')
        p=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT)
        manifest={'task_id':task.id,'attempt':attempt,'srun':cmd,'resources':asdict(resources),
                  'started':start,'prepared':time.time(),'forward_common':common,'forward':forward,
                  'native_cwd':task.cwd,'execution_cwd':str(work)}
        (directory/'transfer.json').write_text(json.dumps(manifest,indent=2))
        return {'process':p,'log':log,'directory':directory,'work':work,'manifest':manifest,
                'task':task,'attempt':attempt,'resources':resources}

    def collect(self, handle, validate):
        code=handle['process'].poll()
        if code is None: return None
        handle['log'].close();task=handle['task'];manifest=handle['manifest']
        valid=False
        try:
            # Failed steps retain their scratch for diagnosis; publish only a
            # successful complete transfer before scientific validation.
            if code==0:
                manifest['backward']=contract_copy(handle['work'],task.cwd,task.contract['backward_files'])
                valid=bool(validate(task))
        except Exception as error:
            manifest['validation_error']=repr(error)
        manifest.update(ended=time.time(),exit_code=code,outputs_validated=valid)
        (handle['directory']/'transfer.json').write_text(json.dumps(manifest,indent=2))
        return code,valid


class FIFOScheduler:
    """Single-node ledger; Slurm is authoritative for the actual CPU/GRES binding."""
    def __init__(self, manager, runtime, capacity, request, validate, journal):
        self.manager=manager;self.runtime=runtime;self.capacity=capacity
        self.request=request;self.validate=validate;self.active={}
        self.journal=Path(journal);self.journal.parent.mkdir(parents=True,exist_ok=True)

    def emit(self, kind, **values):
        with self.journal.open('a') as f:
            f.write(json.dumps({'time':time.time(),'kind':kind,**values})+'\n');f.flush()

    def free(self):
        used=[asdict(h['resources']) for h in self.active.values()]
        return Resources(**{k:v-sum(u[k] for u in used) for k,v in asdict(self.capacity).items()})

    def tick(self):
        for key, handle in list(self.active.items()):
            result=self.runtime.collect(handle,self.validate)
            if result is None: continue
            self.manager.finish(key,handle['attempt'],*result)
            self.emit('task_finished',task_id=key,attempt=handle['attempt'],exit_code=result[0],validated=result[1])
            del self.active[key]
            if result != (0,True): raise RuntimeError('task failed: '+key)
        ready={t.id:t for t in self.manager.ready_tasks()}
        # Manager stays unchanged; rowid is the persisted insertion order, not
        # lexicographic task id. Skip temporarily blocked resource requests.
        order=[r[0] for r in self.manager.db.execute('SELECT id FROM tasks ORDER BY rowid')]
        for key in order:
            if key not in ready: continue
            task=ready[key];need=self.request(task)
            if not need.fits(self.capacity): raise ValueError('task cannot fit allocation: '+key)
            if not need.fits(self.free()): continue
            attempt=self.manager.begin(key)
            try: self.active[key]=self.runtime.launch(task,attempt,need)
            except Exception:
                self.manager.finish(key,attempt,1,False)
                raise
            self.emit('task_started',task_id=key,attempt=attempt,resources=asdict(need),free=asdict(self.free()))
        snapshot={'scopes':self.manager.db.execute('SELECT * FROM scopes').fetchall(),
                  'tasks':self.manager.db.execute('SELECT id,state,attempt FROM tasks ORDER BY rowid').fetchall(),
                  'events':self.manager.events_after()}
        self.emit('graph_snapshot',graph=snapshot)
