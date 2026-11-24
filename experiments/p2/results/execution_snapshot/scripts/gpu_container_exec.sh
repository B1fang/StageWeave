#!/bin/bash
set -euo pipefail
for key in HIP_VISIBLE_DEVICES ROCR_VISIBLE_DEVICES CUDA_VISIBLE_DEVICES; do
  if [[ -v "$key" ]]; then export "SINGULARITYENV_${key}=${!key}"; fi
done
export SW_VENDOR_PY="$SW_GPU_STAGE/python"
exec singularity exec --cleanenv --bind "/opt/hyhal:/opt/hyhal:ro,$SW_GPU_STAGE/hylog:/var/log/hylog" --env "SW_VENDOR_PY=$SW_VENDOR_PY,SW_GPU_STAGE=$SW_GPU_STAGE,SW_ROOT=$SW_ROOT,SW_GPU_RUN=$SW_GPU_RUN,P2_ROOT=$P2_ROOT,P2_RUN=$P2_RUN" "$SW_GPU_STAGE/vendor.sqsh" bash -c '
  source "$SW_GPU_STAGE/vendor_env.sh"
  exec "$@"
' _ "$@"
