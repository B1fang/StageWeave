"""Development runtime: run a TaskSpec's shell command locally, no isolation."""
import subprocess
from pathlib import Path


class LocalRuntime:
    """Control-plane development only. Runs real shell commands, no HPC resource isolation."""
    def execute(self, task, validate):
        with open(Path(task.cwd)/task.outlog, 'w') as stdout:
            if task.errlog == task.outlog:
                p = subprocess.run(['bash','-c',task.command], cwd=task.cwd, stdout=stdout, stderr=subprocess.STDOUT)
            else:
                with open(Path(task.cwd)/task.errlog, 'w') as stderr:
                    p = subprocess.run(['bash','-c',task.command], cwd=task.cwd, stdout=stdout, stderr=stderr)
        return p.returncode, bool(validate(task)) if p.returncode == 0 else False
