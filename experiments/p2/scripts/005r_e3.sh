#!/bin/bash
set -euo pipefail
[[ $(cat "$P2_RUN/results/004b.exit") == 0 && $(cat "$P2_RUN/results/004d.exit") == 0 ]]
cd "$P2_RUN/results/005"
cp "$P2_ROOT/scripts/task_exec.e3.sh" "$P2_ROOT/scripts/task_exec.sh"
source "$P2_ROOT/scripts/cpu_env.sh"
mkdir -p "$P2_RUN/runtime_sources"
cp "$SW_SITE/dpgen/generator/run.py" "$P2_RUN/runtime_sources/dpgen_run.py"
cp "$SW_SITE/dpdispatcher/submission.py" "$P2_RUN/runtime_sources/dpdispatcher_submission.py"
cp "$SW_SITE/dpgen/dispatcher/Dispatcher.py" "$P2_RUN/runtime_sources/dpgen_dispatcher.py"
python3 "$P2_ROOT/scripts/gpu_monitor.py" "$PWD/gpu_timeseries.jsonl" "$PWD/GPU_STOP" & mon=$!
trap 'touch GPU_STOP; wait "$mon"' EXIT
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/e3_driver.py"
