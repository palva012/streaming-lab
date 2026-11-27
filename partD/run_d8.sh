#!/bin/bash
# Part D extra: stronger overload (6,000 msg/s) so the big buffer's limit is reached.
cd "$(dirname "$0")/.."
PY=.venv/bin/python
use_conf() { cp "partD/configs/telegraf_$1.conf" telegraf.conf; sg docker -c "docker restart telegraf" >/dev/null; sleep 15; echo "--- telegraf config: $1"; }
run() { echo "=== $(date +%T) $1"; $PY partB/run_b.py "$1" 10 "$2" "$3" --procs 4 --outdir partD/data --probe-period 0.5 --drain-max 600; sleep 30; }
use_conf big_buffer; run D8_bigbuf_burst30_6000      600 30
                     run D9_bigbuf_sustained180_6000 600 180
use_conf baseline;   run D10_baseline_burst30_6000   600 30
echo "=== ALL DONE $(date +%T)"
