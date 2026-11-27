"""Part B runner: one load test at a given rate, with loss attribution and latency.

usage: python partB/run_b.py <label> <n_devices> <rate_hz> <seconds> [--procs P]
       [--outdir partD/data] [--probe-period 0.1] [--agg S] [--drain-max 300]

Writes partB/data/<label>/:
  loadgen.json      generator summary (sent per device, achieved rate)
  counts.csv        per device: sent, rows stored, distinct seq, max seq, missing
  latency.csv.gz    every stored message: device, seq, t_ms, telegraf_ms (point time)
  probe.csv         load-0 only: t_ms and the time each point was first seen in a query
  broker_sys.csv    every $SYS value received during the run (time series)
  telegraf_internal.csv  Telegraf internal_* metrics for the run window
  docker_stats.csv  container CPU/memory samples during the run
  broker_sendq.csv  (Part D) bytes queued in Mosquitto's TCP send buffer towards Telegraf, ~1/s
  summary.json      the numbers used in the report

Latency definitions (all on the host clock; generator, containers and probe share it):
  device->Telegraf  = point _time (Telegraf stamps on receipt) - t_ms
  end-to-end (probe) = time the point was first returned by an InfluxDB query - t_ms.
    The probe polls every PROBE_PERIOD s, so this is an upper bound that can be
    late by up to one poll period plus the query's own time.
"""
import argparse, csv, gzip, io, json, os, re, subprocess, sys, threading, time, urllib.request
import numpy as np
import pandas as pd
import paho.mqtt.client as mqtt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INFLUX = "http://localhost:8086"
TOKEN = "lab-token-not-a-secret"
PROBE_PERIOD = 0.1
SYS_TOPICS = ["$SYS/broker/publish/messages/received", "$SYS/broker/publish/messages/sent",
              "$SYS/broker/publish/messages/dropped", "$SYS/broker/messages/received",
              "$SYS/broker/messages/sent", "$SYS/broker/store/messages/count",
              "$SYS/broker/clients/connected", "$SYS/broker/load/messages/received/1min",
              "$SYS/broker/load/publish/dropped/1min"]


def flux(q, timeout=300):
    req = urllib.request.Request(f"{INFLUX}/api/v2/query?org=course", data=q.encode(),
                                 headers={"Authorization": f"Token {TOKEN}",
                                          "Content-Type": "application/vnd.flux",
                                          "Accept": "application/csv"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        txt = r.read().decode()
    # Flux CSV: several tables separated by blank lines, each with its own header
    frames = []
    for block in re.split(r"\r?\n\r?\n", txt.strip()):
        if block.strip():
            frames.append(pd.read_csv(io.StringIO(block)))
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    return df.drop(columns=[c for c in df.columns if c.startswith("Unnamed") or c in ("result", "table")])


def rfc(t):
    return pd.Timestamp(t, unit="s", tz="UTC").strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def influx_metrics():
    txt = urllib.request.urlopen(f"{INFLUX}/metrics", timeout=10).read().decode()
    out = {"write_2xx": 0, "write_other": 0, "storage_dropped_points": 0.0}
    for line in txt.splitlines():
        if line.startswith("http_api_requests_total{") and 'path="/api/v2/write"' in line:
            v = float(line.rsplit(" ", 1)[1])
            out["write_2xx" if 'status="2XX"' in line else "write_other"] += v
        elif line.startswith("storage_writer_dropped_points_sum"):
            out["storage_dropped_points"] += float(line.rsplit(" ", 1)[1])
    return out


class SysWatcher:
    """Subscribes straight to Mosquitto's $SYS topics (independent of the pipeline)."""
    def __init__(self):
        self.rows, self.latest = [], {}
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="partB-sys")
        self.c.on_connect = lambda c, u, f, rc, p=None: [c.subscribe(t) for t in SYS_TOPICS]
        self.c.on_message = self.on_msg
        self.c.connect("localhost", 1883); self.c.loop_start()

    def on_msg(self, c, u, m):
        t = time.time(); k = m.topic.replace("$SYS/broker/", "")
        try:
            v = float(m.payload)
        except ValueError:
            return
        self.latest[k] = (t, v); self.rows.append((t, k, v))

    def wait_fresh(self, after, timeout=15):
        """Wait until every counter has been republished after time `after`."""
        end = time.time() + timeout
        while time.time() < end:
            if self.latest and all(self.latest.get(k.replace("$SYS/broker/", ""), (0,))[0] > after
                                   for k in SYS_TOPICS[:3]):
                return {k: v for k, (t, v) in self.latest.items()}
            time.sleep(0.2)
        return {k: v for k, (t, v) in self.latest.items()}

    def stop(self):
        self.c.loop_stop(); self.c.disconnect()


class DockerStats(threading.Thread):
    def __init__(self, path):
        super().__init__(daemon=True); self.path = path; self.running = True

    def run(self):
        with open(self.path, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["t", "container", "cpu_pct", "mem"])
            while self.running:
                r = subprocess.run(["sg", "docker", "-c",
                                    "docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}'"],
                                   capture_output=True, text=True)
                t = time.time()
                for line in r.stdout.strip().splitlines():
                    n, cpu, mem = line.split(",", 2)
                    w.writerow([f"{t:.3f}", n, cpu.rstrip("%"), mem])
                f.flush()


class BrokerSendQ(threading.Thread):
    """Bytes Mosquitto has queued in its TCP send buffers towards Telegraf (broker queue depth)."""
    def __init__(self, path, telegraf_ip):
        super().__init__(daemon=True); self.path = path; self.ip = telegraf_ip; self.running = True

    def run(self):
        with open(self.path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "sendq_total_bytes", "sendq_max_conn_bytes", "telegraf_recvq_bytes"])
            while self.running:
                t0 = time.time()
                r = subprocess.run(["sg", "docker", "-c", "docker exec mosquitto netstat -tn; echo ===; "
                                    "docker exec telegraf cat /proc/net/tcp"], capture_output=True, text=True)
                broker, _, tg = r.stdout.partition("===")
                q = [int(l.split()[2]) for l in broker.splitlines()
                     if l.startswith("tcp") and f" {self.ip}:" in l]
                # Telegraf side: rx_queue (hex) of its sockets to port 1883 (0x075B) = bytes received, not yet read
                rx = [int(l.split()[4].split(":")[1], 16) for l in tg.splitlines()[1:]
                      if len(l.split()) > 4 and l.split()[2].endswith(":075B")]
                w.writerow([f"{time.time():.3f}", sum(q), max(q) if q else 0, sum(rx)]); f.flush()
                time.sleep(max(0, 1 - (time.time() - t0)))


class Probe(threading.Thread):
    """Polls InfluxDB for load-0 and records when each point first becomes visible."""
    def __init__(self, t0, period=PROBE_PERIOD):
        super().__init__(daemon=True); self.t0 = t0; self.seen = {}; self.running = True
        self.period = period
        self.polls = 0; self.query_s = []

    def run(self):
        while self.running:
            q_start = time.time()
            start = max(self.t0, q_start - 5)
            try:
                df = flux(f'from(bucket:"telemetry") |> range(start: {rfc(start)}) '
                          f'|> filter(fn:(r)=>r._measurement=="telemetry" and r.device=="load-0" and r._field=="t_ms") '
                          f'|> keep(columns:["_time","_value"])', timeout=30)
            except Exception:
                df = pd.DataFrame()
            q_end = time.time(); self.polls += 1; self.query_s.append(q_end - q_start)
            for tm, v in zip(df.get("_time", []), df.get("_value", [])):
                if tm not in self.seen:
                    self.seen[tm] = (float(v), q_start, q_end)
            time.sleep(max(0, self.period - (time.time() - q_start)))


def telemetry_count(t0, t1):
    df = flux(f'from(bucket:"telemetry") |> range(start:{rfc(t0)}, stop:{rfc(t1)}) '
              f'|> filter(fn:(r)=>r._measurement=="telemetry" and r._field=="seq") |> group() |> count()')
    return int(df["_value"].iloc[0]) if len(df) else 0


def pct(a, p):
    return float(np.percentile(a, p)) if len(a) else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label"); ap.add_argument("n", type=int)
    ap.add_argument("rate", type=float); ap.add_argument("secs", type=float)
    ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--no-probe", action="store_true")
    ap.add_argument("--probe-period", type=float, default=PROBE_PERIOD)
    ap.add_argument("--outdir", default=os.path.join(HERE, "data"))
    ap.add_argument("--agg", type=float, default=0.0)
    ap.add_argument("--drain-max", type=float, default=300)
    a = ap.parse_args()
    out = os.path.join(a.outdir, a.label); os.makedirs(out, exist_ok=True)

    sysw = SysWatcher()
    t_pre = time.time()
    sys_before = sysw.wait_fresh(t_pre)
    inf_before = influx_metrics()
    ds = DockerStats(os.path.join(out, "docker_stats.csv")); ds.start()
    tg_ip = subprocess.run(["sg", "docker", "-c", "docker inspect telegraf --format "
                            "'{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}'"],
                           capture_output=True, text=True).stdout.strip()
    sq = BrokerSendQ(os.path.join(out, "broker_sendq.csv"), tg_ip); sq.start()
    t0 = time.time()
    probe = None
    if not a.no_probe:
        probe = Probe(t0, a.probe_period); probe.start()

    gen = subprocess.run([sys.executable, os.path.join(ROOT, "loadgen.py"), "localhost", str(a.n),
                          str(a.rate), str(a.secs), "--procs", str(a.procs), "--agg", str(a.agg),
                          "--summary", os.path.join(out, "loadgen.json")],
                         capture_output=True, text=True)
    print(gen.stdout.strip(), gen.stderr.strip()[-2000:])
    lg = json.load(open(os.path.join(out, "loadgen.json")))

    # drain: wait until everything sent is stored, or the count stops growing for 15 s
    t_gen_end = time.time(); last, last_change = -1, time.time()
    while True:
        n = telemetry_count(lg["t_start"] - 2, time.time() + 1)
        if n != last:
            last, last_change = n, time.time()
        if n >= lg["sent"] or time.time() - last_change > 15 or time.time() - t_gen_end > a.drain_max:
            break
        time.sleep(1)
    t_drained = last_change
    if probe:
        time.sleep(1); probe.running = False; probe.join()
    t_post = time.time()
    sys_after = sysw.wait_fresh(t_post + 0.1)
    inf_after = influx_metrics()
    ds.running = False; ds.join(timeout=10)
    sq.running = False; sq.join(timeout=10)
    sysw.stop()

    w0, w1 = lg["t_start"] - 2, t_post + 5
    # --- every stored message: device, seq, t_ms, Telegraf receive time ---
    df = flux(f'from(bucket:"telemetry") |> range(start:{rfc(w0)}, stop:{rfc(w1)}) '
              f'|> filter(fn:(r)=>r._measurement=="telemetry" and (r._field=="seq" or r._field=="t_ms")) '
              f'|> pivot(rowKey:["_time","device"], columnKey:["_field"], valueColumn:"_value") '
              f'|> keep(columns:["_time","device","seq","t_ms"]) |> group()')
    df["telegraf_ms"] = pd.to_datetime(df["_time"]).astype("int64") / 1e6
    df = df.drop(columns="_time")
    df["seq"] = df["seq"].astype(int); df["t_ms"] = df["t_ms"].astype(np.int64)
    df["lat_tg_ms"] = df["telegraf_ms"] - df["t_ms"]
    with gzip.open(os.path.join(out, "latency.csv.gz"), "wt") as f:
        df.to_csv(f, index=False, float_format="%.3f")

    # --- per-device counts ---
    rows = []
    for d in range(a.n):
        name = f"load-{d}"; s = df[df.device == name]["seq"]; sent = lg["per_device_sent"][d]
        rows.append(dict(device=name, sent=sent, stored_rows=len(s), distinct_seq=s.nunique(),
                         max_seq=int(s.max()) if len(s) else -1, missing=sent - s.nunique()))
    counts = pd.DataFrame(rows); counts.to_csv(os.path.join(out, "counts.csv"), index=False)

    # --- probe (end-to-end, visible-in-DB) ---
    pr = {}
    if probe:
        p = pd.DataFrame([(k, v[0], v[1], v[2]) for k, v in probe.seen.items()],
                         columns=["_time", "t_ms", "query_start", "query_end"])
        p["lat_visible_ms"] = p["query_start"] * 1000 - p["t_ms"]   # visible before this query began
        p.to_csv(os.path.join(out, "probe.csv"), index=False, float_format="%.3f")
        lv = p["lat_visible_ms"].values
        pr = dict(probe_points=len(p), probe_polls=probe.polls,
                  probe_query_median_ms=1000 * float(np.median(probe.query_s)),
                  e2e_median_ms=pct(lv, 50), e2e_p95_ms=pct(lv, 95), e2e_max_ms=float(lv.max()) if len(lv) else float("nan"))

    # --- broker time series and Telegraf internal metrics for the window ---
    pd.DataFrame(sysw.rows, columns=["t", "counter", "value"]).to_csv(os.path.join(out, "broker_sys.csv"), index=False)
    ti = flux(f'from(bucket:"telemetry") |> range(start:{rfc(t0 - 5)}, stop:{rfc(w1)}) '
              f'|> filter(fn:(r)=>r._measurement=~/^internal_(gather|write|agent)$/) '
              f'|> keep(columns:["_time","_measurement","_field","_value","alias","output"]) |> group()')
    ti.to_csv(os.path.join(out, "telegraf_internal.csv"), index=False)

    def tdelta(meas, field, alias=None):
        x = ti[(ti._measurement == meas) & (ti._field == field)]
        if alias is not None and "alias" in x:
            x = x[x["alias"] == alias]
        x = x.sort_values("_time")
        return float(x["_value"].iloc[-1] - x["_value"].iloc[0]) if len(x) > 1 else float("nan")

    def tmax(meas, field):
        x = ti[(ti._measurement == meas) & (ti._field == field)]
        return float(x["_value"].max()) if len(x) else float("nan")

    lat = df["lat_tg_ms"].values
    dsdf = pd.read_csv(os.path.join(out, "docker_stats.csv"))
    gen_window = dsdf[(dsdf.t >= lg["t_start"]) & (dsdf.t <= lg["t_end"])]
    cpu = gen_window.groupby("container")["cpu_pct"].agg(["mean", "max"]).round(1).to_dict("index")
    stored = int(counts.distinct_seq.sum())
    S = dict(label=a.label, n_devices=a.n, rate_hz=a.rate, secs=a.secs, procs=a.procs,
             target_msg_s=lg["target_msg_s"], achieved_send_msg_s=lg["achieved_msg_s"],
             requested=lg["requested"], sent=lg["sent"], gen_errors=lg["gen_errors"],
             stored_distinct=stored, stored_rows=int(counts.stored_rows.sum()),
             missing=int(counts.missing.sum()),
             received_over_sent=stored / max(1, lg["sent"]),
             ingest_msg_s=stored / max(1e-9, (df["telegraf_ms"].max() - df["telegraf_ms"].min()) / 1000) if len(df) else 0,
             drain_s_after_last_send=t_drained - lg["t_end"],
             broker_publish_received=sys_after.get("publish/messages/received", np.nan) - sys_before.get("publish/messages/received", np.nan),
             broker_publish_sent=sys_after.get("publish/messages/sent", np.nan) - sys_before.get("publish/messages/sent", np.nan),
             broker_publish_dropped=sys_after.get("publish/messages/dropped", np.nan) - sys_before.get("publish/messages/dropped", np.nan),
             # internal_gather is tagged per input alias; for mqtt_consumer one message = one metric
             telegraf_mqtt_received=tdelta("internal_gather", "metrics_gathered", "telemetry"),
             telegraf_write_dropped=tdelta("internal_write", "metrics_dropped"),
             telegraf_agent_dropped=tdelta("internal_agent", "metrics_dropped"),
             telegraf_buffer_max=tmax("internal_write", "buffer_size"),
             telegraf_write_errors=tdelta("internal_write", "errors"),
             influx_write_2xx=inf_after["write_2xx"] - inf_before["write_2xx"],
             influx_write_non2xx=inf_after["write_other"] - inf_before["write_other"],
             influx_storage_dropped_points=inf_after["storage_dropped_points"] - inf_before["storage_dropped_points"],
             lat_tg_median_ms=pct(lat, 50), lat_tg_p95_ms=pct(lat, 95), lat_tg_max_ms=float(lat.max()) if len(lat) else float("nan"),
             cpu_during_send=cpu, **pr)
    json.dump(S, open(os.path.join(out, "summary.json"), "w"), indent=1, default=float)
    keys = ["target_msg_s", "achieved_send_msg_s", "sent", "stored_distinct", "missing", "received_over_sent",
            "broker_publish_received", "broker_publish_dropped", "telegraf_mqtt_received", "telegraf_write_dropped",
            "telegraf_buffer_max", "influx_write_non2xx", "lat_tg_median_ms", "lat_tg_p95_ms", "lat_tg_max_ms",
            "e2e_median_ms", "e2e_p95_ms", "e2e_max_ms", "drain_s_after_last_send"]
    print(json.dumps({k: (round(S[k], 3) if isinstance(S.get(k), float) else S.get(k)) for k in keys}, indent=0))
    print("cpu during send:", cpu)


if __name__ == "__main__":
    main()
