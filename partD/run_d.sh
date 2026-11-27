#!/bin/bash
# Part D: buffer vs edge-aggregation runs against InfluxDB throttled to 0.2 CPU.
# Run from the repo root. Restores the baseline telegraf.conf at the end.
cd "$(dirname "$0")/.."
PY=.venv/bin/python
use_conf() {   # copy a Telegraf config into place and restart Telegraf
  cp "partD/configs/telegraf_$1.conf" telegraf.conf
  sg docker -c "docker restart telegraf" >/dev/null; sleep 15
  echo "--- telegraf config: $1"
}
run() {        # label hz secs [extra args]
  echo "=== $(date +%T) $1"
  $PY partB/run_b.py "$1" 10 "$2" "$3" --procs 4 --outdir partD/data --probe-period 0.5 "${@:4}"
  sleep 30
}
use_conf baseline;    run D2_baseline_burst70     400 70
use_conf buffer_only; run D3_bufonly_sustained120 400 120
use_conf big_buffer;  run D4_bigbuf_burst70       400 70  --drain-max 400
                      run D5_bigbuf_sustained120  400 120 --drain-max 400
use_conf baseline;    run D6_edge_agg1s_120       400 120 --agg 1
echo "=== ALL DONE $(date +%T)"
