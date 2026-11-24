#!/bin/bash
set -euo pipefail
source "$P2_ROOT/scripts/cpu_env.sh"
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/analyze_e2.py" "$P2_RUN/results/004"
/usr/local/python3.12/bin/python3 "$P2_ROOT/scripts/validate_e1_e2.py" "$P2_RUN"
