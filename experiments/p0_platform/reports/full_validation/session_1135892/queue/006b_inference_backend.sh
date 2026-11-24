#!/bin/bash
set -euo pipefail
source "$SW_ROOT/runtime_env.sh"
export LD_PRELOAD="$SW_ROOT/runtime_lib/libsqlite3.so.0"
model="$SW_ROOT/session_${SLURM_JOB_ID}/results/004_train_colocate/frozen_model.pb"
srun --exact --exclusive --mpi=none -n1 -c2 --mem=5G --gres=none --cpu-bind=cores dp --tf test -m "$model" -s "$SW_ROOT/minimal_case/initial" -n 2 > inference.log 2>&1
srun --exact --exclusive --mpi=none -n1 -c2 --mem=5G --gres=dcu:1 --cpu-bind=cores python3 - <<'PY' > backend_evidence.json
import json, sqlite3
import tensorflow as tf
import torch
print(json.dumps(dict(sqlite=sqlite3.sqlite_version,
    tensorflow=tf.__version__, tf_built_rocm=tf.test.is_built_with_rocm(),
    tf_built_cuda=tf.test.is_built_with_cuda(),
    tf_gpu_devices=[str(x) for x in tf.config.list_physical_devices('GPU')],
    torch=torch.__version__, torch_hip=torch.version.hip,
    torch_gpu_available=torch.cuda.is_available()),indent=2))
PY
