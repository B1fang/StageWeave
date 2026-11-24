import json
import os
import sys
import torch

assert torch.version.hip is not None, 'Framework has no HIP backend'
print(json.dumps(dict(torch=torch.__version__,hip=torch.version.hip,
                      available=torch.cuda.is_available(),count=torch.cuda.device_count(),
                      visible_env={k:os.getenv(k) for k in ('HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','CUDA_VISIBLE_DEVICES')})),file=sys.stderr,flush=True)
if not torch.cuda.is_available():
    torch.cuda.init()  # Preserve the runtime's diagnostic rather than only a bool.
assert torch.cuda.is_available(), 'DCU unavailable in this framework'
assert torch.cuda.device_count() == 1
properties = torch.cuda.get_device_properties(0)
a = torch.arange(128, device='cuda', dtype=torch.float64)
value = (a * a).sum().item()
torch.cuda.synchronize()
assert value == sum(i*i for i in range(128))
print(json.dumps(dict(torch=torch.__version__, hip=torch.version.hip,
                     device_count=torch.cuda.device_count(), device=str(properties),
                     arch=getattr(properties,'gcnArchName',None), value=value),indent=2))
