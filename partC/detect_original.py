"""Streaming anomaly detection for the MQTT -> (Kafka/Telegraf) -> InfluxDB ->
Grafana lab.

A streaming consumer that reads sensor messages (here: from a CSV replay or an
MQTT topic), maintains online statistics, flags anomalies by three methods, and
writes an `anomaly` field back so Grafana can overlay it. Designed so students
can test the detector offline (`replay`) before wiring the live bus.

Methods (all causal / online -- no peeking ahead):
  1. robust z-score on a rolling window (median + MAD): spikes
  2. EWMA residual + EWMA of variance: level shifts / drift
  3. rate-of-change gate: impossible jumps (stuck-then-jump, dropouts)
  4. flatline gate: a stuck sensor reads a constant -> zero variance for too long.
     Spike/shift detectors are BLIND to this (no variance to trigger on), so a
     real pipeline needs it as a separate check.
"""
import sys, argparse, json, math
from collections import deque
import numpy as np


class Detector:
    def __init__(self, win=60, z_thresh=4.0, ewma_alpha=0.05, roc_max=None,
                 flat_run=8, flat_eps=1e-3):
        self.buf = deque(maxlen=win)
        self.z_thresh = z_thresh
        self.alpha = ewma_alpha
        self.ewma = None
        self.ewvar = None
        self.roc_max = roc_max          # max plausible change per sample (units)
        self.prev = None
        self.flat_run = flat_run        # how many identical samples = stuck
        self.flat_eps = flat_eps
        self.flat_count = 0

    def update(self, x):
        reasons = []
        # --- 1. robust z-score (median + MAD) over the window ---
        z = 0.0
        if len(self.buf) >= 10:
            med = np.median(self.buf)
            mad = np.median(np.abs(np.array(self.buf) - med)) or 1e-9
            z = 0.6745 * (x - med) / mad            # 0.6745: MAD->sigma for normal
            if abs(z) > self.z_thresh:
                reasons.append("spike")
        # --- 2. EWMA residual + EWMA variance (level shift / drift) ---
        es = 0.0
        if self.ewma is None:
            self.ewma, self.ewvar = x, 1.0
        else:
            resid = x - self.ewma
            self.ewma += self.alpha * resid
            self.ewvar = (1 - self.alpha) * (self.ewvar + self.alpha * resid * resid)
            es = resid / math.sqrt(self.ewvar + 1e-9)
            if abs(es) > self.z_thresh:
                reasons.append("shift")
        # --- 3. rate-of-change gate ---
        if self.roc_max is not None and self.prev is not None:
            if abs(x - self.prev) > self.roc_max:
                reasons.append("jump")
        # --- 4. flatline / stuck sensor (variance collapse) ---
        if self.prev is not None and abs(x - self.prev) <= self.flat_eps:
            self.flat_count += 1
        else:
            self.flat_count = 0
        if self.flat_count >= self.flat_run:
            reasons.append("flatline")
        self.prev = x
        self.buf.append(x)
        return dict(z=round(z, 2), ewma_z=round(es, 2),
                    anomaly=int(bool(reasons)), reasons=",".join(reasons))


def synth(n=2000, seed=0):
    """A temperature-like signal with injected faults, for offline testing."""
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    base = 25 + 3 * np.sin(2 * np.pi * t / 600)      # slow daily-ish cycle
    x = base + rng.normal(0, 0.3, n)
    truth = np.zeros(n, int)
    x[700:705] += 8;         truth[700:705] = 1       # spike burst
    x[1100:1300] += 4;       truth[1100:1300] = 1     # level shift (stuck heater)
    x[1600:1615] = x[1599];  truth[1600:1615] = 1     # sensor stuck (flatline)
    x[1800] += 15;           truth[1800] = 1          # single huge jump
    return t, x, truth


def score(pred, truth, tol=3):
    """Event-level precision/recall with a small matching tolerance."""
    tp = fp = 0
    pred_idx = np.flatnonzero(pred)
    truth_idx = set(np.flatnonzero(truth))
    matched = set()
    for p in pred_idx:
        hit = next((q for q in range(p - tol, p + tol + 1) if q in truth_idx), None)
        if hit is not None:
            tp += 1; matched.add(hit)
        else:
            fp += 1
    # recall by distinct truth events (contiguous runs); an event counts as
    # detected if any flag falls inside the run (+/- tol), not just near its start
    runs, start, prev = [], None, -10
    for q in sorted(truth_idx):
        if q - prev > 1:
            if start is not None:
                runs.append((start, prev))
            start = q
        prev = q
    if start is not None:
        runs.append((start, prev))
    pred_set = set(int(p) for p in pred_idx)
    detected = sum(any(p in pred_set for p in range(s - tol, e + tol + 1))
                   for s, e in runs)
    prec = tp / max(1, tp + fp)
    rec = detected / max(1, len(runs))
    return prec, rec, len(runs), tp, fp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["replay", "live"])
    ap.add_argument("csv", nargs="?")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--win", type=int, default=60)
    ap.add_argument("--z", type=float, default=4.0)
    ap.add_argument("--roc", type=float, default=5.0)
    a = ap.parse_args()

    if a.mode == "replay":
        if a.csv:
            import pandas as pd
            d = pd.read_csv(a.csv)
            x = d["value"].values; truth = d.get("truth", np.zeros(len(x))).values
        else:
            _, x, truth = synth()
        det = Detector(win=a.win, z_thresh=a.z, roc_max=a.roc)
        pred = np.zeros(len(x), int)
        for i, v in enumerate(x):
            pred[i] = det.update(float(v))["anomaly"]
        prec, rec, nev, tp, fp = score(pred, truth)
        print(f"events={nev}  detected_recall={rec:.2f}  precision={prec:.2f}  "
              f"(tp={tp} fp={fp})  flags={pred.sum()}")
        return

    if a.mode == "live":
        import paho.mqtt.client as mqtt
        det = Detector(win=a.win, z_thresh=a.z, roc_max=a.roc)
        def on_connect(c, u, f, rc, props=None): c.subscribe("lab/stream/+/telemetry")
        def on_message(c, u, m):
            d = json.loads(m.payload)
            r = det.update(float(d["value"]))
            d.update(r)
            c.publish(m.topic.replace("telemetry", "scored"), json.dumps(d))
            if r["anomaly"]:
                print(f"ANOMALY {m.topic}: value={d['value']} {r['reasons']}", flush=True)
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        c.on_connect, c.on_message = on_connect, on_message
        c.connect(a.broker, 1883); c.loop_forever()


if __name__ == "__main__":
    main()
