"""Combine Part B runs into tables and plots.

usage: python partB/analyze_b.py
reads  partB/data/r<rate>_rep<k>/summary.json
writes partB/results_runs.csv (one row per run), partB/results_by_rate.csv
       (mean and std over repeats), partB/plots/*.png
"""
import glob, json, os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
PLOTS = os.path.join(HERE, "plots"); os.makedirs(PLOTS, exist_ok=True)
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e5e5e5"
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
                     "font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
                     "axes.spines.top": False, "axes.spines.right": False, "lines.linewidth": 2,
                     "lines.markersize": 6, "legend.frameon": False, "savefig.dpi": 200})

runs = []
for p in sorted(glob.glob(os.path.join(HERE, "data", "r*_rep*", "summary.json"))):
    s = json.load(open(p))
    cpu = s.pop("cpu_during_send", {})
    for c, v in cpu.items():
        s[f"cpu_mean_{c}"] = v["mean"]; s[f"cpu_max_{c}"] = v["max"]
    runs.append(s)
R = pd.DataFrame(runs).sort_values(["target_msg_s", "label"])


def telegraf_steady(label):
    """Telegraf write time and intake rate in the steady part of a run (5-55 s)."""
    d = os.path.join(HERE, "data", label)
    t0 = json.load(open(os.path.join(d, "loadgen.json")))["t_start"]
    ti = pd.read_csv(os.path.join(d, "telegraf_internal.csv"))
    ti["t"] = (pd.to_datetime(ti._time, format="ISO8601", utc=True) - pd.Timestamp(0, tz="UTC")).dt.total_seconds() - t0
    ti = ti[(ti.t > 5) & (ti.t < 55)]
    wt = ti[(ti._measurement == "internal_write") & (ti._field == "write_time_ns")]
    g = ti[(ti._measurement == "internal_gather") & (ti._field == "metrics_gathered") & (ti["alias"] == "telemetry")].sort_values("t")
    rate = (g._value.iloc[-1] - g._value.iloc[0]) / (g.t.iloc[-1] - g.t.iloc[0])
    return wt._value.median() / 1e6, rate


R[["telegraf_write_ms_median", "telegraf_intake_msg_s"]] = [telegraf_steady(l) for l in R.label]
R["lossy"] = R.missing > 0
R.to_csv(os.path.join(HERE, "results_runs.csv"), index=False)

cols = ["achieved_send_msg_s", "ingest_msg_s", "sent", "stored_distinct", "missing", "received_over_sent",
        "broker_publish_received", "broker_publish_dropped", "telegraf_mqtt_received", "telegraf_write_dropped",
        "telegraf_buffer_max", "influx_write_non2xx", "lat_tg_median_ms", "lat_tg_p95_ms", "lat_tg_max_ms",
        "e2e_median_ms", "e2e_p95_ms", "e2e_max_ms", "drain_s_after_last_send"] + \
       [c for c in R.columns if c.startswith("cpu_mean_")]
cols = [c for c in cols if c in R]
G = R.groupby("target_msg_s")[cols].agg(["mean", "std", "min", "max"])
G.columns = [f"{a}_{b}" for a, b in G.columns]
G.reset_index().to_csv(os.path.join(HERE, "results_by_rate.csv"), index=False)
rates = G.index.values


POS = {r: i for i, r in enumerate(rates)}
R["rep"] = R.label.str.extract(r"rep(\d+)").astype(int)
R["x"] = R.target_msg_s.map(POS) + (R.rep - 2) * 0.17     # 3 repeats side by side
MODES = [(False, BLUE, "o", "no loss"), (True, ORANGE, "s", "loss")]


def cat_axis(ax, xlabel="Offered load (msg/s); one dot per 60 s run"):
    ax.set_xticks(range(len(rates))); ax.set_xticklabels([f"{int(r):,}" for r in rates])
    ax.set_xlim(-0.6, len(rates) - 0.4); ax.set_xlabel(xlabel)


def dots(ax, col, filled=True, label=True):
    for lossy, color, mk, lab in MODES:
        x = R[R.lossy == lossy]
        if not len(x):
            continue
        kw = dict(color=color) if filled else dict(facecolors="white", edgecolors=color, linewidths=1.5)
        ax.scatter(x.x, x[col], marker=mk, s=34, zorder=3, label=lab if label else None,
                   **({**kw, "edgecolors": "white", "linewidths": 0.8} if filled else kw))


def save(fig, name):
    fig.tight_layout(); fig.savefig(os.path.join(PLOTS, name)); plt.close(fig)


# 1. throughput: msg/s stored in InfluxDB, every run, with the offered rate as a dash
fig, ax = plt.subplots(figsize=(6.4, 3.4))
ax.scatter(range(len(rates)), rates, marker="_", s=400, color=INK2, linewidths=1.5, label="offered", zorder=2)
dots(ax, "ingest_msg_s")
ax.set_yscale("log"); ax.set_yticks([100, 500, 1000, 2000, 5000, 10000])
ax.set_yticklabels(["100", "500", "1,000", "2,000", "5,000", "10,000"]); ax.minorticks_off()
ax.set_ylabel("Stored in InfluxDB (msg/s, log)"); ax.legend(loc="upper left")
ax.set_title("Ingest throughput vs offered load", color=INK, fontsize=11)
cat_axis(ax); save(fig, "b1_throughput.png")

# 2. delivery ratio, every run
fig, ax = plt.subplots(figsize=(6.4, 3.2))
ax.axhline(1.0, color=INK2, lw=1, ls="--")
dots(ax, "received_over_sent")
ax.set_ylim(0.4, 1.04); ax.set_ylabel("Received / sent")
for r in rates:
    v = R[R.target_msg_s == r].received_over_sent
    ax.annotate(f"{int((v < 1).sum())}/{len(v)} lossy", (POS[r], 1.0), xytext=(0, 6), textcoords="offset points",
                ha="center", fontsize=8, color=INK)
ax.legend(loc="lower left"); ax.set_title("Delivery ratio per run", color=INK, fontsize=11)
cat_axis(ax); save(fig, "b2_delivery_ratio.png")

# 3. latency, every run: median (filled) and p95 (hollow)
fig, axes = plt.subplots(1, 2, figsize=(7.6, 3.4), sharey=True)
for ax, pre, title in [(axes[0], "lat_tg", "Device \u2192 Telegraf"), (axes[1], "e2e", "End to end (visible in InfluxDB)")]:
    dots(ax, f"{pre}_median_ms", True, ax is axes[0])
    dots(ax, f"{pre}_p95_ms", False, False)
    ax.set_yscale("log"); ax.set_title(title, color=INK, fontsize=10)
    cat_axis(ax, "Offered load (msg/s)"); ax.tick_params(axis="x", labelrotation=45)
axes[0].set_ylabel("Latency (ms, log)")
axes[0].scatter([], [], marker="o", color=INK2, s=30, label="median (filled)")
axes[0].scatter([], [], marker="o", facecolors="white", edgecolors=INK2, s=30, label="p95 (hollow)")
axes[0].legend(loc="upper left", fontsize=8)
save(fig, "b3_latency.png")

# 4. CPU per container while sending (mean over the send window, every run)
fig, axes = plt.subplots(1, 3, figsize=(7.6, 2.8), sharey=True)
for ax, c in zip(axes, ["mosquitto", "telegraf", "influxdb"]):
    dots(ax, f"cpu_mean_{c}", True, ax is axes[0])
    ax.set_title(c, color=INK, fontsize=10); cat_axis(ax, "Offered load (msg/s)")
    ax.tick_params(axis="x", labelrotation=60, labelsize=7)
axes[0].set_ylabel("Mean CPU (% of one core)"); axes[0].legend(loc="upper left", fontsize=8)
save(fig, "b4_cpu.png")

# 5. timeline of one overloaded run: latency climbs (queue fills) before the loss
def timeline(label, name):
    d = os.path.join(HERE, "data", label)
    if not os.path.exists(os.path.join(d, "latency.csv.gz")):
        return
    lg = json.load(open(os.path.join(d, "loadgen.json"))); t0 = lg["t_start"]
    df = pd.read_csv(os.path.join(d, "latency.csv.gz"))
    send_s = (df.t_ms / 1000 - t0).astype(int); recv_s = (df.telegraf_ms / 1000 - t0).astype(int)
    lat = df.groupby(send_s)["lat_tg_ms"].median() / 1000
    stored = df.groupby(send_s).size() / lg["target_msg_s"]
    rate = df.groupby(recv_s).size()
    fig, axes = plt.subplots(1, 3, figsize=(7.4, 2.8))
    axes[0].plot(lat.index, lat.values, color=BLUE)
    axes[0].set_title("Latency by send time", color=INK, fontsize=10); axes[0].set_ylabel("Median latency (s)")
    axes[1].plot(stored.index, stored.values, color=BLUE); axes[1].set_ylim(0, 1.05)
    axes[1].set_title("Fraction stored, by send time", color=INK, fontsize=10); axes[1].set_ylabel("Stored / sent")
    axes[2].plot(rate.index, rate.values, color=BLUE)
    axes[2].axhline(lg["target_msg_s"], color=INK2, lw=1, ls="--")
    axes[2].annotate("offered", (rate.index.min(), lg["target_msg_s"]), xytext=(2, -11),
                     textcoords="offset points", fontsize=8, color=INK2)
    axes[2].set_ylim(0, lg["target_msg_s"] * 1.1)
    axes[2].set_title("Telegraf receive rate", color=INK, fontsize=10); axes[2].set_ylabel("msg/s")
    for ax in axes:
        ax.set_xlabel("Seconds since run start")
    fig.suptitle(f"Overload timeline: {label.replace('_', ' ')} ({int(lg['target_msg_s']):,} msg/s offered)",
                 color=INK, fontsize=11)
    fig.tight_layout(); fig.savefig(os.path.join(PLOTS, name)); plt.close(fig)


timeline("r10000_rep1", "b5_timeline_10000.png")
timeline("r4000_rep2", "b5_timeline_4000.png")

# 6. every run: Telegraf intake vs offered (shows the two operating modes)
fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.2))
ax = axes[0]
ax.scatter(range(len(rates)), rates, marker="_", s=300, color=INK2, linewidths=1.5, label="offered", zorder=2)
dots(ax, "telegraf_intake_msg_s")
ax.set_ylabel("Telegraf MQTT intake (msg/s)"); ax.set_title("Telegraf intake, every run", color=INK, fontsize=10)
cat_axis(ax, "Offered load (msg/s)"); ax.tick_params(axis="x", labelrotation=45); ax.legend(loc="upper left", fontsize=8)
ax = axes[1]
for lossy, color, mk, lab in [(False, BLUE, "o", "no loss"), (True, ORANGE, "s", "loss")]:
    x = R[(R.lossy == lossy) & (R.target_msg_s >= 2000)]
    ax.scatter(x.telegraf_write_ms_median, x.telegraf_intake_msg_s, color=color, marker=mk, s=36, label=lab,
               edgecolors="white", linewidths=1, zorder=3)
ax.set_xlabel("Median InfluxDB write time per batch (ms)"); ax.set_ylabel("Telegraf MQTT intake (msg/s)")
ax.set_title("Intake vs write time (runs ≥ 2,000 msg/s)", color=INK, fontsize=10)
fig.tight_layout(); fig.savefig(os.path.join(PLOTS, "b6_telegraf_modes.png")); plt.close(fig)
R.to_csv(os.path.join(HERE, "results_runs.csv"), index=False)
print(R[["label", "received_over_sent", "missing", "broker_publish_dropped", "telegraf_intake_msg_s",
         "telegraf_write_ms_median"]].round(3).to_string(index=False))

pd.set_option("display.width", 200, "display.max_columns", 40)
show = ["achieved_send_msg_s_mean", "ingest_msg_s_mean", "received_over_sent_mean", "received_over_sent_min",
        "missing_mean", "broker_publish_dropped_mean", "telegraf_write_dropped_mean", "telegraf_buffer_max_max",
        "influx_write_non2xx_mean", "lat_tg_median_ms_mean", "lat_tg_p95_ms_mean", "lat_tg_max_ms_mean",
        "e2e_median_ms_mean", "e2e_p95_ms_mean", "e2e_max_ms_mean"]
print(G[[c for c in show if c in G]].round(4).T)
print("runs:", len(R), "plots ->", PLOTS)
