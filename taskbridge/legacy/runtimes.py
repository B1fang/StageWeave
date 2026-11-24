"""Historical runtime defaults: DPDispatcher staging, E3 nested-wrapper guard."""
from ..adapters.dpdispatcher.staging import DispatcherStaging
from ..runtime.multinode import MultiNodeSlurmRuntime as _MultiNodeSlurmRuntime
from ..runtime.slurm import SlurmRuntime as _SlurmRuntime

E3_NESTED_WRAPPERS = ('e3_md_step.sh', 'e3_fp_step.sh')


class SlurmRuntime(_SlurmRuntime):
    def __init__(self, root, job_id, node, launcher, *, staging=None, gres='dcu',
                 forbidden_commands=E3_NESTED_WRAPPERS):
        super().__init__(root, job_id, node, launcher, staging=staging or DispatcherStaging(),
                         gres=gres, forbidden_commands=forbidden_commands)


class MultiNodeSlurmRuntime(_MultiNodeSlurmRuntime):
    def __init__(self, root, job_id, launcher=None, *, staging=None, gres='dcu'):
        super().__init__(root, job_id, launcher, staging=staging or DispatcherStaging(), gres=gres)
