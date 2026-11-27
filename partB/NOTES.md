# Part B results (measured 2026-11-26, 22:03-22:55 PST, this laptop)

Setup: 10 simulated devices (loadgen.py, 4 processes), QoS 0, 60 s per run, 3 repeats per rate,
interleaved order. Host clock for t_ms, so no clock skew. Telegraf defaults: flush_interval 1 s,
metric_batch_size 1000, metric_buffer_limit 10000, mqtt_consumer max_undelivered_messages 1000 (default).
Host: AMD A8-7410, 4 cores, 10 GB RAM; generator and all containers share these 4 cores.

Generator capacity alone (topic with no subscriber, 10 s): 50 devices x 200 Hz reached 6,625 msg/s
with 1 process and 9,845 with 4. 10 devices x 1,000 Hz with 4 processes reached 9,995 msg/s, so all
runs use 10 devices. In every pipeline run, achieved send rate was within 0.1% of target
(partB/data/gen_capacity, results_runs.csv).

## Throughput and loss (results_runs.csv, plots b1, b2)
| Offered msg/s | Runs with loss | Received/sent per run |
|---|---|---|
| 100, 500, 2,000 | 0/3 each | 1.000 |
| 3,000 | 1/3 | 1.000, 0.950, 1.000 |
| 4,000 | 3/3 | 0.620, 0.722, 0.730 |
| 5,000 | 0/3 | 1.000 x3 |
| 6,000 | 3/3 | 0.924, 0.924, 0.961 |
| 10,000 | 3/3 | 0.454, 0.541, 0.569 |

Ceiling for this configuration: 2,000 msg/s is the highest rate with zero loss in every run.
Above that, whether a run loses data depends on which Telegraf mode it falls into (below).

## Loss attribution (stage = Mosquitto -> Telegraf)
- Generator: 0 publish errors in every run. Broker $SYS publish/messages/received = sent, every run.
- Telegraf: metrics_dropped = 0 in every run; buffer never above ~1,013 (limit 10,000).
- InfluxDB: 0 non-2xx write responses; 0 storage dropped points, every run.
- Everything Telegraf received was stored (telegraf_mqtt_received = stored, every run).
- Mosquitto $SYS publish/messages/dropped equals missing exactly in every lossy run without a disconnect
  (e.g. 4,000 rep2: 66,623 missing = 66,623 dropped). Mosquitto log: "Outgoing messages are being dropped
  for client Telegraf-Consumer-..." (its per-client queue to the slow subscriber is full, QoS 0).
- 3 runs (10k rep1, 10k rep2, 4k rep1) also had a Telegraf keep-alive timeout ("pingresp not received,
  disconnecting", partB/data/logs/telegraf.log): the PINGRESP was stuck behind the backlog. On disconnect the
  in-flight backlog is discarded and NOT counted by $SYS (10k rep1: 327,359 missing, 41,143 counted).

## Why Telegraf is slow: two operating modes (plot b6)
Telegraf's MQTT intake (internal_gather metrics_gathered, alias telemetry) per run, 5-55 s:
- Good mode: keeps up to ~5,000-5,200 msg/s; median InfluxDB write time per batch 24-63 ms.
- Slow mode (3,000 rep2 and all three 4,000 runs): ~2,260-2,370 msg/s from the first seconds of the run;
  median write time 99-110 ms.
Telegraf only reads from MQTT while < 1,000 messages are undelivered (max_undelivered_messages), so
slower writes mean slower reading; the broker queue fills and Mosquitto drops. What triggers slow mode was
NOT identified (container CPU looks the same in both modes). Say so in the report.
No container used a full core (Telegraf plateau ~50-54 %, Mosquitto ~30 %, InfluxDB ~50 %; plot b4).

## Latency (plot b3, b5)
- Device -> Telegraf (point time - t_ms), no-loss runs: median ~3 ms up to 3,000; p95 6 ms at 100,
  17 ms at 2,000, 45 ms at 3,000; at 5,000 median 84-222 ms.
- End to end (probe: first query that returns the point - t_ms; load-0 only; poll ~0.13 s, so upper bound
  with ~0.15 s resolution): median ~550 ms / p95 ~1 s at 100-500 msg/s (points wait for the 1 s
  flush_interval); falls to ~310 ms at 2,000 and ~230 ms at 3,000 because the 1,000-point batch fills
  before the 1 s timer.
- Overloaded runs: latency climbs steadily before loss starts. 4,000 rep2: median latency rises from 0.3 s
  to ~16 s over 20 s; first broker drop at t = 22.9 s (plot b5_timeline_4000). 10k rep1: latency of
  messages sent at 0-5 s was 2.6 s, at 20-25 s 27 s.
- Caveat: the probe queries InfluxDB ~10 times/s, which adds InfluxDB CPU (~30-40 % of a core at 100 msg/s).

## Files
run_b.py (one run), run_all.sh and run_ceiling.sh (sweeps), analyze_b.py (tables + plots),
results_runs.csv, results_by_rate.csv, data/<run>/ (raw), data/logs/, plots/.
