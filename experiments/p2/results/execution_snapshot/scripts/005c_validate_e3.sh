#!/bin/bash
set -euo pipefail
[[ $(cat "$P2_RUN/results/005r.exit") == 0 ]]
source "$P2_ROOT/scripts/cpu_env.sh"
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/validate_e3.py" "$P2_RUN/results/005"
