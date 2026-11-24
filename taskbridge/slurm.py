"""Single-node Slurm runtime and compatibility scheduler names.

Scheduling logic lives in :mod:`taskbridge.engine`; ``FIFOScheduler`` and
``LPTScheduler`` are the engine with a PoolLedger and a fixed policy.
"""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import time
from .execution import select_payload
from .resources import Resources
from .staging import DispatcherStaging, contract_copy, copy_item  # re-exported
from .engine import Scheduler
from .ledger import PoolLedger
from .policy import FIFOPolicy, LPTPolicy


class SlurmRuntime:
    """Single-node Job-Step runtime.

    ``staging`` moves the Task's files (default: DPDispatcher contract);
    ``gres`` is the accelerator GRES name of the allocation;
    ``forbidden_commands`` lets an Adapter reject commands that must never be
    wrapped in a Step (for example wrappers that call srun themselves).
    """
    def __init__(self, root, job_id, node, launcher, *, staging=None, gres='dcu',
                 forbidden_commands=()):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.job_id=str(job_id);self.node=node;self.launcher=str(Path(launcher).resolve())
        self.staging=staging or DispatcherStaging();self.gres=gres
        self.forbidden_commands=tuple(forbidden_commands)
        if str(os.environ.get('SLURM_JOB_ID'))!=self.job_id:
            raise RuntimeError('runtime must execute inside the target allocation')

    def record_initialization(self, capacity, output_path, *, strategy, scheduler_name,
                              eta_enabled, source_version):
        """Persist the runtime/allocation contract before the first Task.

        ``scontrol`` is queried from inside the allocation so the record
        contains Slurm's actual TRES, independently of the requested values.
        """
        text = ''
        try:
            text = subprocess.run(['scontrol', 'show', 'job', self.job_id],
                                  text=True, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError) as error:
            text = 'scontrol_error=' + repr(error)
        def tres(prefix):
            import re
            row = next((line for line in text.splitlines()
                        if line.strip().startswith(prefix + '=')), '')
            match = re.search(r'cpu=(\d+).*?mem=([^,]+).*?gres/'+re.escape(self.gres)+r'=(\d+)', row)
            return ({'cpus': int(match.group(1)), 'memory': match.group(2),
                     'dcus': int(match.group(3))} if match else None)
        env = {key: os.environ.get(key) for key in sorted(os.environ)
               if key.startswith(('SW_', 'SLURM_', 'CUDA_VISIBLE_DEVICES',
                                  'ROCR_VISIBLE_DEVICES', 'HIP_VISIBLE_DEVICES'))}
        record = {
            'time': time.time(),
            'allocation_id': self.job_id,
            'node': self.node,
            'slurm_requested': tres('ReqTRES'),
            'slurm_allocated': tres('AllocTRES'),
            'stageweave_capacity': asdict(capacity),
            'strategy': strategy,
            'scheduler_class': scheduler_name,
            'eta_enabled': bool(eta_enabled),
            'environment': env,
            'source_version': source_version,
            'scontrol_show_job': text,
        }
        Path(output_path).write_text(json.dumps(record, indent=2, sort_keys=True))
        return record

    def launch(self, task, attempt, resources):
        if resources.cpus <= 0 or resources.memory_mib <= 0 or resources.dcus < 0: raise ValueError("invalid task resources")
        start=time.time()
        directory=self.root/task.id/str(attempt);directory.mkdir(parents=True,exist_ok=False)
        stage=directory/'stage';stage.mkdir()
        work=stage/Path(task.cwd).name;work.mkdir()
        if any(x in task.command for x in self.forbidden_commands):
            raise ValueError('nested srun wrapper rejected')
        staged=self.staging.prepare(task,stage,work)
        common,forward=staged['forward_common'],staged['forward']
        execution = (task.contract or {}).get('execution', {})
        payload = task.command
        restart_value = None
        if execution.get('status') == 'resolved' and execution.get('launcher') in {'srun', 'mpirun', 'mpiexec', 'mpiexec.hydra'}:
            payload, restart_value = select_payload(execution, work)
        elif execution.get('status') == 'resolved' and execution.get('launcher') == 'torchrun':
            raise ValueError('torchrun topology is parsed but Runtime remapping is not enabled')
        spec={'task_id':task.id,'attempt':attempt,'command':task.command,'payload':payload,
              'execution':execution,'restart_value':restart_value,'cwd':str(work),
              'outlog':task.outlog,'errlog':task.errlog,'resources':asdict(resources),
              'host_metadata':str(directory/'step.json')}
        (directory/'step_spec.json').write_text(json.dumps(spec,indent=2))
        cmd=['srun','--jobid='+self.job_id,'--exclusive','--exact','--mpi=none',
             '--nodes=1','--ntasks=1','--cpus-per-task='+str(resources.cpus),
             '--mem='+str(resources.memory_mib)+'M','--gres='+(self.gres+':'+str(resources.dcus) if resources.dcus else 'none'),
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
                manifest['backward']=self.staging.collect(task,handle['work'])
                valid=bool(validate(task))
        except Exception as error:
            manifest['validation_error']=repr(error)
        manifest.update(ended=time.time(),exit_code=code,outputs_validated=valid)
        (handle['directory']/'transfer.json').write_text(json.dumps(manifest,indent=2))
        return code,valid



class FIFOScheduler(Scheduler):
    """Compatibility name: engine + PoolLedger + FIFOPolicy."""
    def __init__(self, manager, runtime, capacity, request, validate, journal, predictor=None, **kw):
        super().__init__(manager, runtime, PoolLedger(capacity, request),
                         FIFOPolicy(predictor=predictor), validate, journal, **kw)
        self.request = request


class LPTScheduler(Scheduler):
    """Compatibility name: engine + PoolLedger + LPTPolicy."""
    def __init__(self, manager, runtime, capacity, request, validate, journal, *, predictor, **kw):
        super().__init__(manager, runtime, PoolLedger(capacity, request),
                         LPTPolicy(predictor=predictor), validate, journal, **kw)
        self.request = request
