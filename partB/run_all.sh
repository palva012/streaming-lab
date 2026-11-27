#!/bin/bash
# Part B sweep: 4 rates x 3 repeats, 60 s each, 10 devices, interleaved order.
# Run from the repo root:  bash partB/run_all.sh
cd "$(dirname "$0")/.."
PY=.venv/bin/python
for rep in 1 2 3; do
  for hz in 10 50 200 1000; do
    rate=$((hz * 10))
    echo "=== $(date +%T) rate=${rate} msg/s rep=${rep}"
    $PY partB/run_b.py "r${rate}_rep${rep}" 10 "$hz" 60 --procs 4
    sleep 20
  done
done
echo "=== ALL DONE $(date +%T)"
