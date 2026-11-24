#!/bin/bash
set -euo pipefail
[[ $(cat "$P2_RUN/results/008.exit") == 0 ]]
source "$P2_ROOT/scripts/cpu_env.sh"
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/validate_e3.py" "$P2_RUN/results/008"
/usr/local/python3.12/bin/python3 - <<'CHECK'
import os,json
from pathlib import Path
r=Path(os.environ['P2_RUN'])/'results';ref=r/'005/native_barrier'
for mode in ['native_barrier','ready_system']:
 for i in range(2):
  path=f'iter.000001/00.train/{i:03d}/input.json'
  assert json.loads((ref/path).read_text())==json.loads((r/'008'/mode/path).read_text()),(mode,i)
(r/'008/original_native_training_input_equivalence.json').write_text(json.dumps({'passed':True,'original_reference':'005/native_barrier','both_v2_modes_exact_training_input_match':True},indent=2))
CHECK
