# Part D results (measured 2026-11-27, 02:55-03:46 PST)

Setup: InfluxDB limited with `docker update --cpus 0.2 influxdb`; 10 simulated devices (loadgen.py, 4 processes),
QoS 0. Runner partB/run_b.py with --outdir partD/data --probe-period 0.5 (probe polls every 0.5 s so it does not
eat the throttled DB's CPU; end-to-end numbers are therefore upper bounds with ~0.5 s resolution). New evidence
recorded every ~1 s: Mosquitto's TCP send queue to Telegraf (netstat inside the broker container) and Telegraf's
TCP receive queue from the broker (/proc/net/tcp inside the Telegraf container). Analysis: partD/analyze_d.py ->
partD/results_runs.csv, partD/plots/. After the runs the CPU limit was removed (container recreated from
docker-compose.yml: `docker update --cpus 0` did NOT clear the limit) and telegraf.conf restored to baseline.

## 1. Throttled ramp, 40 s runs (plot d2_throttled_ramp.png)
| Offered msg/s | Delivered | Device->Telegraf median / max | End-to-end median / max |
|---|---|---|---|
| 500 | 1.000 | 0.003 s / 0.026 s | 0.88 s / 1.42 s |
| 1,000 | 1.000 | 0.003 s / 0.59 s | 0.86 s / 1.79 s |
| 2,000 | 1.000 | 0.090 s / 1.59 s | 0.67 s / 2.36 s |
| 3,000 | 1.000 | 6.64 s / 7.50 s | 7.02 s / 8.08 s |
| 4,000 | 1.000 | 6.45 s / 16.0 s | 6.87 s / 17.0 s |
Latency grows by three orders of magnitude while nothing is lost yet: the buffers are filling.

## 2. Propagation, sustained 4,000 msg/s for 120 s, default Telegraf (D1, plot d1_propagation_sustained4000.png)
- 0-30 s: Telegraf's kernel receive queue fills 1.2 -> 4.3 MB; Mosquitto's send queue stays ~0; Telegraf takes in
  ~2,850 msg/s of the 4,000; median latency 1.6 -> 14 s; 100 % of messages still stored.
- 30-60 s: Telegraf's receive queue saturates (~4.8 MB); now Mosquitto's send queue fills (0.1 -> 3.5 MB); latency
  14 -> 27 s; still no loss.
- ~70 s on: both TCP buffers full, Mosquitto's per-client queue overflows: "Outgoing messages are being dropped for
  client Telegraf-Consumer-..." ($SYS publish/messages/dropped: 87,288 in total).
- ~103 s: Telegraf's MQTT input hits its keep-alive timeout ("pingresp not received, disconnecting"); everything
  still queued in the two TCP buffers (~8 MB) is thrown away; messages sent 76-104 s were all lost and NOT counted
  by $SYS. Total: 316,338 of 480,000 stored (0.659); missing 163,662 = 87,288 counted + 76,374 at the disconnect.
- Telegraf itself dropped nothing (metrics_dropped 0) and its buffer never exceeded 1,032 of 10,000.
- Answer to "does Telegraf drop, or does the broker queue back up?": the queue backs up into the broker, and the
  broker drops. Why: Telegraf's mqtt_consumer stops reading once max_undelivered_messages (default 1,000) are
  waiting for InfluxDB, so Telegraf's 10,000-metric buffer is never used.

## 3. Bigger buffer vs edge aggregation (plots d3_cures_compared.png, d4_bigbuffer_burst_vs_sustained.png)
| Run | Load | Telegraf config | Delivered | Broker drops | Telegraf buffer max | End-to-end max |
|---|---|---|---|---|---|---|
| D2 | 4,000/s, 70 s burst | default | 0.897 | 28,932 | 1,013 | 14.5 s |
| D1 | 4,000/s, 120 s | default | 0.659 | 87,288 (+disconnect) | 1,032 | 29.6 s |
| D3 | 4,000/s, 120 s | metric_buffer_limit 100,000 only | 0.718 | 135,409 | 1,019 | 16.9 s |
| D4 | 4,000/s, 70 s burst | buffer 100,000 + max_undelivered 100,000 | 1.000 | 0 | 21,094 | 5.1 s |
| D5 | 4,000/s, 120 s | buffer 100,000 + max_undelivered 100,000 | 1.000 | 0 | 51,939 | 5.1 s |
| D7 | 4,000/s, 300 s | buffer 100,000 + max_undelivered 100,000 | 1.000 | 0 | 91,940 | 5.0 s |
| D10 | 6,000/s, 30 s burst | default | 0.619 | 68,613 | 1,013 | 9.7 s |
| D8 | 6,000/s, 30 s burst | buffer 100,000 + max_undelivered 100,000 | 1.000 | 0 | 70,177 | 6.7 s |
| D9 | 6,000/s, 180 s | buffer 100,000 + max_undelivered 100,000 | 0.660 | 240,810 (+2 disconnects) | 100,000 | 5.2 s |
| D6 | 4,000 samples/s, 120 s, edge 1 s mean (10 msg/s) | default | 1.000 | 0 | 2 | 0.91 s |
- Raising metric_buffer_limit alone (D3) changes nothing: the buffer still peaks at ~1,000 and the broker drops.
- With read-ahead (max_undelivered_messages raised to match), the buffer is actually used: it absorbs bursts (D4, D8)
  and, at 4,000/s, even 300 s (D7), because read-ahead also raised the sink's throughput (below).
- At 6,000/s sustained (D9) the buffer reaches its 100,000 limit after ~60 s, Telegraf stops reading again, the
  broker drops 240,810 and Telegraf disconnects twice (03:38:25, 03:39:41); 712,314 of 1,080,000 stored. A buffer
  delays loss; it does not prevent it when the average input rate exceeds what the sink can take.
- Throughput into the throttled InfluxDB (internal_write metrics_written, steady part of each run, includes ~100/s
  of Telegraf's own stats): default 2,723-3,156 metrics/s (median write 119-141 ms); read-ahead 3,553-4,053/s
  (median write 218-226 ms). The 1,000-message read limit makes Telegraf stop and wait between batches.
- Edge aggregation (D6): the same 10 devices sample 4,000 times/s in total but publish one 1 s mean each (with n,
  min, max): 1,200 messages, all stored, broker/Telegraf/InfluxDB nearly idle (InfluxDB 8.9 % CPU, Telegraf 7.2 %),
  end-to-end max 0.91 s. Every device-second has data (coverage 1.000, longest gap 0 s). What is lost is known in
  advance: the shape inside each second (kept: mean, min, max, count).
- Random loss for comparison: device-seconds with at least one stored sample = 0.717 (D1, longest gap 27 s),
  0.842 (D3, 7 s), 0.783 (D9, 16 s), 0.867 (D10), 0.976 (D2). Lost data comes in whole-second blocks (queue
  overflow, disconnects), so gaps are unpredictable and can hide a fault.
