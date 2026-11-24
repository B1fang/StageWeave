#!/usr/bin/env bash
set -u
root=${1:?remote experiment root}
py=/usr/local/python3.12/bin/python3
for d in "$root"/results/resource_*; do
  [ -d "$d" ] || continue
  [ -f "$d/final.exit" ] || continue
  [ "$(cat "$d/final.exit")" = 0 ] || continue
  ref="$d/native_reference"; stage="$d/stageweave"
  [ -f "$ref/rng.final.pkl" ] && [ -f "$stage/lifecycle.jsonl" ] || continue
  "$py" "$root/stageweave_p4/scripts/verify_p4.py" "$ref" "$stage" > "$d/scientific_verify.json" 2>&1 || true
  "$py" "$root/stageweave_p4/scripts/analyze_1170724.py" "$d" > "$d/timing_analysis.json" 2>&1 || true
  "$py" "$root/stageweave_resource/scripts/audit_p4_resources.py" "$stage" \
    --gpu-timeseries "$d/gpu_timeseries.jsonl" --output "$d/resource_audit" > "$d/resource_audit.log" 2>&1 || true
  if grep -q '"passed": true' "$d/scientific_verify.json" 2>/dev/null; then
    echo PASS > "$d/postprocess_status"
  else
    echo SCIENTIFIC_VERIFY_FAILED > "$d/postprocess_status"
  fi
done
