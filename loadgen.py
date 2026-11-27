"""Load generator for the streaming lab (Part B).

usage: python loadgen.py <broker> <n_devices> <rate_hz> <seconds> [--procs P]
                         [--summary out.json] [--prefix lab/stream] [--agg SECONDS]

Each simulated device "load-<i>" publishes JSON to <prefix>/load-<i>/telemetry:
  {"device": "load-0", "t_ms": <host clock, ms>, "seq": <0,1,2,...>, "value": ...}

- seq is a per-device counter starting at 0, so received/sent and gaps can be
  counted per device in InfluxDB.
- t_ms uses this host's clock (same clock as the containers), so there is no
  device/host clock skew in the latency numbers.
- value is a smooth wave plus noise, different per device so each device is
  its own line in Grafana: 20 + 5*dev + 2*sin(2*pi*t/(60+15*dev) + dev) + N(0, 0.2)
- Sends are scheduled on an absolute timeline (start + k*period), so the rate
  stays at rate_hz even if a single send is slow. If the generator cannot keep
  up, it falls behind schedule; the summary reports the rate actually achieved.
- One MQTT connection (and thread) per device, as in the handout. --procs splits
  the devices over P processes so one Python process (GIL) is not the limit.
- --agg S (edge aggregation, Part D): each device still samples at rate_hz but
  publishes one message every S seconds with the mean of those samples, plus
  n, min and max. seq then counts aggregated messages.
- "sent" counts only publishes the MQTT client accepted (rc == 0); refused
  publishes are counted separately as gen_errors. QoS 0, as in the handout.
"""
import argparse, json, math, random, threading, time
from multiprocessing import Pool
import paho.mqtt.client as mqtt


def run_device(dev, broker, rate, secs, prefix, t_start, out, agg=0.0):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"loadgen-{dev}")
    c.connect(broker, 1883)
    c.loop_start()
    period = 1.0 / rate
    rng = random.Random(dev)                 # reproducible noise per device
    offset, wave_s = 20 + 5 * dev, 60 + 15 * dev
    seq = errors = k = 0               # k = samples taken, seq = messages published
    acc, next_pub = [], t_start + agg
    last = None
    while True:
        due = t_start + k * period
        if due >= t_start + secs:
            break
        delay = due - time.time()
        if delay > 0:
            time.sleep(delay)
        now = time.time()
        value = offset + 2 * math.sin(2 * math.pi * (now - t_start) / wave_s + dev) + rng.gauss(0, 0.2)
        k += 1
        if agg:
            acc.append(value)
            if now < next_pub and t_start + k * period < t_start + secs:
                continue
            msg = {"device": f"load-{dev}", "t_ms": int(now * 1000), "seq": seq,
                   "value": round(sum(acc) / len(acc), 3), "n": len(acc),
                   "min": round(min(acc), 3), "max": round(max(acc), 3)}
            acc = []; next_pub += agg
        else:
            msg = {"device": f"load-{dev}", "t_ms": int(now * 1000),
                   "seq": seq, "value": round(value, 3)}
        info = c.publish(f"{prefix}/load-{dev}/telemetry", json.dumps(msg), qos=0)
        if info.rc == mqtt.MQTT_ERR_SUCCESS:
            last = info
        else:
            errors += 1
        seq += 1
    t_last = time.time()
    if last is not None:
        last.wait_for_publish(timeout=30)    # last message written to the socket
    time.sleep(0.2)
    c.loop_stop()
    c.disconnect()
    out[dev] = dict(sent=seq - errors, gen_errors=errors, t_last_send=t_last, samples=k)


def run_group(args):
    devs, broker, rate, secs, prefix, t_start, agg = args
    out = {}
    ts = [threading.Thread(target=run_device, args=(d, broker, rate, secs, prefix, t_start, out, agg))
          for d in devs]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("broker"); ap.add_argument("n", type=int)
    ap.add_argument("rate", type=float); ap.add_argument("secs", type=float)
    ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--summary")
    ap.add_argument("--prefix", default="lab/stream")
    ap.add_argument("--agg", type=float, default=0.0, help="publish an S-second mean instead of every sample")
    a = ap.parse_args()

    t_start = time.time() + 1.0              # common start time for every device
    groups = [list(range(a.n))[p::a.procs] for p in range(a.procs)]
    jobs = [(g, a.broker, a.rate, a.secs, a.prefix, t_start, a.agg) for g in groups if g]
    with Pool(len(jobs)) as pool:
        per = {}
        for r in pool.map(run_group, jobs):
            per.update(r)
    sent = [per[d]["sent"] for d in range(a.n)]
    t_end = max(v["t_last_send"] for v in per.values())
    s = dict(n_devices=a.n, rate_hz=a.rate, secs=a.secs, procs=a.procs,
             requested=int(a.n * a.rate * a.secs), sent=sum(sent),
             gen_errors=sum(v["gen_errors"] for v in per.values()),
             t_start=t_start, t_end=t_end,
             target_msg_s=a.n * a.rate if not a.agg else a.n / a.agg,
             agg_s=a.agg, samples_taken=sum(v["samples"] for v in per.values()),
             achieved_msg_s=sum(sent) / max(1e-9, t_end - t_start),
             per_device_sent=sent)
    print(f"sent {s['sent']} of {s['requested']} requested ({a.n} devices x {a.rate:g} Hz x "
          f"{a.secs:g} s); achieved {s['achieved_msg_s']:.0f} msg/s over "
          f"{t_end - t_start:.1f} s; gen_errors={s['gen_errors']}")
    if a.summary:
        with open(a.summary, "w") as f:
            json.dump(s, f, indent=1)


if __name__ == "__main__":
    main()
