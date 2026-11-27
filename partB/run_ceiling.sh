#!/bin/bash
# Part B ceiling search: rates between 2000 (no loss) and 10000 (heavy loss).
# 10 devices, 3 repeats, 60 s each, interleaved. Run from the repo root.
cd "$(dirname "$0")/.."
PY=.venv/bin/python
for rep in 1 2 3; do
  for hz in 300 400 500 600; do
    rate=$((hz * 10))
    echo "=== $(date +%T) rate=${rate} msg/s rep=${rep}"
    $PY partB/run_b.py "r${rate}_rep${rep}" 10 "$hz" 60 --procs 4
    sleep 20
  done
done
echo "=== ALL DONE $(date +%T)"
