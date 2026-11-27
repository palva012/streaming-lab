#!/bin/bash
# Part D extra: big buffer under a LONGER sustained overload (300 s), to show a buffer only delays loss.
cd "$(dirname "$0")/.."
cp partD/configs/telegraf_big_buffer.conf telegraf.conf; sg docker -c "docker restart telegraf" >/dev/null; sleep 15
echo "--- telegraf config: big_buffer"
echo "=== $(date +%T) D7_bigbuf_sustained300"
.venv/bin/python partB/run_b.py D7_bigbuf_sustained300 10 400 300 --procs 4 --outdir partD/data --probe-period 0.5 --drain-max 600
cp partD/configs/telegraf_baseline.conf telegraf.conf; sg docker -c "docker restart telegraf" >/dev/null
echo "--- telegraf config restored: baseline"
echo "=== ALL DONE $(date +%T)"
