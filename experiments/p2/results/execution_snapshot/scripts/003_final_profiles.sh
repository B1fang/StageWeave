#!/bin/bash
set -euo pipefail
# Apply the new fixed scale only after the old profiles have completed.
tar -xzf /public/home/scnethpc26111/p2_adjusted.tar.gz -C /public/home/scnethpc26111
bash "$P2_ROOT/scripts/002_profiles.sh"
