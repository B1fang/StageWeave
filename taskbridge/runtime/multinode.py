"""Slurm Job-Step runtime for single-node and gang (multi-node MPI) Tasks."""
from __future__ import annotations

from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import subprocess
import time

from ..model.placement import Placement
from .launch import select_payload, stage_marker_in, stage_marker_out
from .payload import write_payload_script


class MultiNodeSlurmRuntime:
    """Slurm Job-Step runtime for single-node and gang MPI tasks."""

    def __init__(self, root, job_id, launcher=None, *, staging, gres='dcu'):
        self.staging = staging
        self.gres = gres
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.job_id = str(job_id)
        self.launcher = str(Path(launcher).resolve()) if launcher else None
        if str(os.environ.get('SLURM_JOB_ID')) != self.job_id:
            raise RuntimeError('runtime must execute inside the target allocation')

    def record_initialization(self, capacity, output_path, *, strategy,
                              scheduler_name, eta_enabled, source_version):
        """Persist the real multi-node allocation before the first Task."""
        text = ''
        try:
            text = subprocess.run(['scontrol', 'show', 'job', self.job_id],
                                  text=True, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError) as error:
            text = 'scontrol_error=' + repr(error)
        def tres(prefix):
            row = next((line for line in text.splitlines()
                        if line.strip().startswith(prefix + '=')), '')
            match = re.search(r'cpu=(\d+).*?mem=([^,]+).*?gres/' + re.escape(self.gres) + r'=(\d+)', row)
            return ({'cpus': int(match.group(1)), 'memory': match.group(2),
                     'dcus': int(match.group(3))} if match else None)
        env = {key: os.environ.get(key) for key in sorted(os.environ)
               if key.startswith(('SW_', 'SLURM_', 'CUDA_VISIBLE_DEVICES',
                                  'ROCR_VISIBLE_DEVICES', 'HIP_VISIBLE_DEVICES'))}
        record = {'time': time.time(), 'allocation_id': self.job_id,
                  'slurm_requested': tres('ReqTRES'),
                  'slurm_allocated': tres('AllocTRES'),
                  'stageweave_capacity': asdict(capacity),
                  'strategy': strategy, 'scheduler_class': scheduler_name,
                  'eta_enabled': bool(eta_enabled), 'environment': env,
                  'source_version': source_version, 'scontrol_show_job': text}
        Path(output_path).write_text(json.dumps(record, indent=2, sort_keys=True))
        return record

    def launch(self, task, attempt, placement: Placement):
        request = placement.request
        directory = self.root / task.id / str(attempt)
        directory.mkdir(parents=True, exist_ok=False)
        # Stage once on the shared filesystem, then use that same directory
        # as the cwd for every rank in the Job Step.  A distributed
        # Task therefore sees one coherent input tree while still receiving
        # per-node Slurm resource limits.
        stage = directory / 'stage'
        stage.mkdir()
        work = stage / Path(task.cwd).name
        work.mkdir()
        contract = task.contract or {}
        staged = self.staging.prepare(task, stage, work)
        common, forward = staged['forward_common'], staged['forward']
        execution = contract.get('execution', {})
        stage_marker_in(execution, task.cwd, work)
        payload, payload_label = task.command, None
        if execution.get('status') == 'resolved':
            launcher = execution.get('launcher')
            if launcher in {'srun', 'mpirun', 'mpiexec', 'mpiexec.hydra'}:
                payload, payload_label = select_payload(execution, work)
            elif launcher == 'torchrun':
                raise ValueError('torchrun topology is parsed but Runtime remapping is not enabled')
        spec = {'task_id': task.id, 'attempt': attempt, 'command': task.command,
                'payload': payload, 'execution': execution, 'payload_label': payload_label,
                'cwd': str(work), 'native_cwd': task.cwd,
                'resources': asdict(request.resources),
                'placement': placement.as_dict(), 'started': time.time()}
        (directory / 'step_spec.json').write_text(json.dumps(spec, indent=2))
        if request.launcher not in {'shell', 'mpi'}:
            raise ValueError(f'unsupported launcher {request.launcher!r}')
        shares = placement.resources_by_node
        uniform = (len({r.cpus for r in shares.values()}) == 1 and
                   len({r.memory_mib for r in shares.values()}) == 1 and
                   len({r.dcus for r in shares.values()}) == 1)
        if not uniform and request.launcher != 'mpi':
            raise ValueError('non-uniform multi-node placement requires launcher=mpi')
        node_resources = next(iter(shares.values()))
        cmd = ['srun', '--jobid=' + self.job_id, '--exclusive', '--exact',
               '--mpi=' + ('pmix' if request.launcher == 'mpi' else 'none')]
        if uniform:
            cmd += ['--nodes=' + str(request.nodes or len(placement.nodes)),
                    '--nodelist=' + ','.join(placement.nodes),
                    '--ntasks-per-node=' + str(request.ranks_per_node),
                    '--cpus-per-task=' + str(request.cpus_per_rank),
                    '--mem=' + str(node_resources.memory_mib) + 'M',
                    '--gres=' + (self.gres + ':' + str(node_resources.dcus) if node_resources.dcus else 'none'),
                    '--cpu-bind=cores', '--chdir=' + str(work)]
        else:
            # Slurm 24 supports heterogeneous Job Steps separated by ':'.
            # Each component has its own node, rank, memory and GRES request,
            # while srun still launches one MPI_COMM_WORLD.
            if any(r.cpus % request.cpus_per_rank for r in shares.values()):
                raise ValueError('non-uniform CPU shares must be divisible by cpus_per_rank')
            for index, node in enumerate(placement.nodes):
                if index:
                    cmd.append(':')
                share = shares[node]
                ranks = share.cpus // request.cpus_per_rank
                if ranks < 1:
                    raise ValueError('non-uniform placement leaves a node without an MPI rank')
                cmd += ['--nodes=1', '--nodelist=' + node,
                        '--ntasks-per-node=' + str(ranks),
                        '--cpus-per-task=' + str(request.cpus_per_rank),
                        '--mem=' + str(share.memory_mib) + 'M',
                        '--gres=' + (self.gres + ':' + str(share.dcus) if share.dcus else 'none'),
                        '--cpu-bind=cores', '--chdir=' + str(work)]
        # `srun --jobid` creates a step from the allocation context and some
        # vendor Slurm configurations do not propagate the batch shell's
        # compiler/MPI library path unless it is explicit.  Preserve the
        # resolved runtime ABI without hard-coding cluster paths.
        library_path = os.environ.get('LD_LIBRARY_PATH')
        if library_path:
            cmd.insert(1, '--export=ALL,LD_LIBRARY_PATH=' + library_path)
            # Some vendor Slurm configurations rebuild the step environment
            # after parsing --export.  Setting the variable in the task
            # process makes the compiler/MPI ABI explicit in either case.
            cmd += ['env', 'LD_LIBRARY_PATH=' + library_path]
        # Use a non-login shell: vendor login profiles can overwrite
        # LD_LIBRARY_PATH after `env` has set the compiler/MPI ABI.
        outlog = work / task.outlog
        errlog = work / task.errlog
        outlog.parent.mkdir(parents=True, exist_ok=True)
        errlog.parent.mkdir(parents=True, exist_ok=True)
        # Keep the application's complete shell payload intact.  Appending a redirect
        # to a command string and passing it through a second ``bash -c``
        # changes precedence for composite commands (for example ``if`` and
        # ``&&``).  A script is an execution boundary, not a parser: the
        # captured payload is copied verbatim and the log redirection is
        # installed before it is evaluated.
        payload_script = write_payload_script(directory / 'payload.sh', payload,
                                              stdout=outlog, stderr=errlog)
        cmd += ['bash', str(payload_script)]
        log = (directory / 'srun.log').open('w')
        process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        manifest = {'task_id': task.id, 'attempt': attempt, 'srun': cmd,
                    'placement': placement.as_dict(), 'started': spec['started'],
                    'directory': str(directory), 'native_cwd': task.cwd,
                    'execution_cwd': str(work), 'forward_common': common,
                    'forward': forward, 'payload_script': str(payload_script),
                    'heterogeneous_step': not uniform}
        (directory / 'transfer.json').write_text(json.dumps(manifest, indent=2))
        return {'process': process, 'log': log, 'directory': directory,
                'manifest': manifest, 'task': task, 'attempt': attempt,
                'work': work}

    def collect(self, handle, validate):
        code = handle['process'].poll()
        if code is None:
            return None
        handle['log'].close()
        backward = []
        valid = False
        if code == 0:
            try:
                backward = self.staging.collect(handle['task'], handle['work'])
                backward += stage_marker_out((handle['task'].contract or {}).get('execution', {}),
                                             handle['work'], handle['task'].cwd)
                valid = bool(validate(handle['task']))
            except Exception as error:
                handle['manifest']['validation_error'] = repr(error)
        manifest = dict(handle['manifest'], ended=time.time(), exit_code=code,
                        backward=backward, outputs_validated=valid)
        (handle['directory'] / 'transfer.json').write_text(json.dumps(manifest, indent=2))
        return code, valid
