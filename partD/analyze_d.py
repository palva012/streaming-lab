"""Part D analysis: backpressure propagation, bigger buffer vs edge aggregation.

usage: python partD/analyze_d.py
reads  partD/data/<run>/ (written by partB/run_b.py with --outdir partD/data)
writes partD/results_runs.csv and partD/plots/*.png
"""
import glob, json, os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data"); PLOTS = os.path.join(HERE, "plots"); os.makedirs(PLOTS, exist_ok=True)
BLUE, ORANGE, AQUA, INK, INK2, GRID = "#257de0", "#f47230", "#00b894", "#191919", "#666666", "#e5e5e5"
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
                     "font.size": 10, "axes.grid": True, "grid.color": GRID, "axes.spines.top": False,
                     "axes.spines.right": False, "lines.linewidth": 1.8, "legend.frameon": False, "savefig.dpi": 200,
                     "axes.edgecolor": INK2, "xtick.color": INK2, "ytick.color": INK2})
EPOCH = pd.Timestamp(0, tz="UTC")


def load(label):
    d = os.path.join(DATA, label)
    lg = json.load(open(os.path.join(d, "loadgen.json"))); t0 = lg["t_start"]
    S = json.load(open(os.path.join(d, "summary.json")))
    lat = pd.read_csv(os.path.join(d, "latency.csv.gz"))
    q = pd.read_csv(os.path.join(d, "broker_sendq.csv")); q["t"] -= t0
    ti = pd.read_csv(os.path.join(d, "telegraf_internal.csv"))
    ti["t"] = (pd.to_datetime(ti._time, format="ISO8601", utc=True) - EPOCH).dt.total_seconds() - t0
    b = pd.read_csv(os.path.join(d, "broker_sys.csv")); b["t"] -= t0
    return dict(lg=lg, S=S, lat=lat, q=q, ti=ti, b=b, t0=t0)


def tseries(ti, meas, field):
    x = ti[(ti._measurement == meas) & (ti._field == field)].sort_values("t")
    return x.t.values, x._value.values


def coverage(R):
    """Share of (device, 1 s) slots of the send window that have at least one stored sample,
    and the longest stored-data gap per device (s)."""
    lg, lat, t0 = R["lg"], R["lat"], R["t0"]
    secs = int(round(lg["t_end"] - t0)); n = lg["n_devices"]
    # an aggregated message is stamped at the END of the window it summarises: count it for that window
    s = ((lat.t_ms / 1000 - t0 - lg.get("agg_s", 0) / 2)).astype(int)
    lat = lat.assign(sec=s)[(s >= 0) & (s < secs)]
    have = lat.groupby("device").sec.apply(lambda v: set(v))
    cov = sum(len(have.get(f"load-{d}", set())) for d in range(n)) / (n * secs)
    gaps = []
    for d in range(n):
        v = sorted(have.get(f"load-{d}", set()))
        edges = [-1] + v + [secs]
        gaps.append(max(b - a - 1 for a, b in zip(edges[:-1], edges[1:])))
    return cov, max(gaps)


runs = sorted(os.path.basename(p) for p in glob.glob(os.path.join(DATA, "*")) if os.path.isdir(p)
              and os.path.exists(os.path.join(p, "summary.json")))
rows = []
for lab in runs:
    R = load(lab); S = R["S"]
    _, buf = tseries(R["ti"], "internal_write", "buffer_size")
    _, tdrop = tseries(R["ti"], "internal_write", "metrics_dropped")
    cov, gap = coverage(R)
    rows.append(dict(label=lab, target_msg_s=S["target_msg_s"], secs=S["secs"], agg_s=R["lg"].get("agg_s", 0),
                     samples_taken=R["lg"].get("samples_taken"), sent=S["sent"], stored=S["stored_distinct"],
                     received_over_sent=S["received_over_sent"], missing=S["missing"],
                     broker_dropped=S["broker_publish_dropped"], telegraf_dropped=(tdrop.max() - tdrop.min()) if len(tdrop) else np.nan,
                     telegraf_buffer_max=buf.max() if len(buf) else np.nan,
                     broker_sendq_max_KB=R["q"].sendq_total_bytes.max() / 1024,
                     telegraf_recvq_max_KB=R["q"].telegraf_recvq_bytes.max() / 1024 if "telegraf_recvq_bytes" in R["q"] else np.nan,
                     lat_tg_median_s=S["lat_tg_median_ms"] / 1000, lat_tg_p95_s=S["lat_tg_p95_ms"] / 1000,
                     lat_tg_max_s=S["lat_tg_max_ms"] / 1000, e2e_median_s=S.get("e2e_median_ms", np.nan) / 1000,
                     e2e_max_s=S.get("e2e_max_ms", np.nan) / 1000, drain_s=S["drain_s_after_last_send"],
                     second_coverage=cov, longest_gap_s=gap,
                     cpu_influxdb=S["cpu_during_send"].get("influxdb", {}).get("mean"),
                     cpu_telegraf=S["cpu_during_send"].get("telegraf", {}).get("mean"),
                     cpu_mosquitto=S["cpu_during_send"].get("mosquitto", {}).get("mean")))
T = pd.DataFrame(rows)
T.to_csv(os.path.join(HERE, "results_runs.csv"), index=False)
pd.set_option("display.width", 250, "display.max_columns", 40)
print(T.round(3).to_string(index=False))


# ---------- d1: propagation timeline of the sustained baseline overload ----------
def propagation(label, name, title):
    R = load(label); lg, lat, q, t0 = R["lg"], R["lat"], R["q"], R["t0"]
    send_s = (lat.t_ms / 1000 - t0).astype(int); recv_s = (lat.telegraf_ms / 1000 - t0).astype(int)
    full = range(0, int(lg["t_end"] - t0))
    med = (lat.groupby(send_s).lat_tg_ms.median() / 1000).reindex(full)            # gap where nothing arrived
    frac = (lat.groupby(send_s).size() / lg["target_msg_s"]).reindex(full, fill_value=0)
    bt, bv = tseries(R["ti"], "internal_write", "buffer_size")
    dr = R["b"][R["b"].counter == "publish/messages/dropped"].sort_values("t")
    end = lg["t_end"] - t0
    fig, axes = plt.subplots(4, 1, figsize=(7.0, 7.4), sharex=True)
    ax = axes[0]
    ax.plot(q.t, q.telegraf_recvq_bytes / 1e6, color=BLUE, label="Telegraf receive queue (kernel)")
    ax.plot(q.t, q.sendq_total_bytes / 1e6, color=ORANGE, label="Mosquitto send queue to Telegraf")
    ax.set_ylabel("Queued (MB)"); ax.legend(loc="upper left", fontsize=8); ax.set_title(title, color=INK, fontsize=11)
    ax = axes[1]
    ax.plot(bt, bv, color=AQUA); ax.set_ylabel("Telegraf buffer\n(metrics)")
    ax = axes[2]
    ax.plot(med.index, med.values, color=BLUE); ax.set_ylabel("Median latency\nby send time (s)")
    ax = axes[3]
    ax.plot(frac.index, frac.values.clip(0, 1.05), color=BLUE, label="stored / sent, by send second")
    # $SYS counters are only republished when they change, so draw them as steps
    ax.plot(dr.t, (dr.value - dr.value.iloc[0]) / max(1, (dr.value - dr.value.iloc[0]).max()), color=ORANGE, ls="--",
            drawstyle="steps-post",
            label=f"broker drops, cumulative (max {int(dr.value.iloc[-1] - dr.value.iloc[0]):,})")
    ax.set_ylim(0, 1.1); ax.set_ylabel("Fraction"); ax.legend(loc="lower left", fontsize=8)
    ax.set_xlabel("Seconds since run start")
    for a in axes:
        a.axvline(end, color=INK2, lw=1, ls=":")
    axes[0].annotate("generator stops", (end, axes[0].get_ylim()[1] * 0.9), xytext=(4, 0), textcoords="offset points",
                     fontsize=8, color=INK2)
    fig.tight_layout(); fig.savefig(os.path.join(PLOTS, name)); plt.close(fig)


if "D1_sustained_4000" in runs:
    propagation("D1_sustained_4000", "d1_propagation_sustained4000.png",
                "Sustained overload, 4,000 msg/s for 120 s, InfluxDB limited to 0.2 CPU")

# ---------- d2: throttled ramp (latency before loss) ----------
ramp = T[T.label.str.startswith("probe_")].sort_values("target_msg_s")
if len(ramp):
    fig, ax = plt.subplots(figsize=(5.6, 3.2))
    x = range(len(ramp))
    ax.plot(x, ramp.lat_tg_median_s, color=BLUE, marker="o", label="median")
    ax.plot(x, ramp.lat_tg_max_s, color=ORANGE, marker="s", label="max")
    for i, r in enumerate(ramp.itertuples()):
        ax.annotate(f"{r.received_over_sent:.2f} delivered", (i, r.lat_tg_max_s), xytext=(0, 6), textcoords="offset points",
                    ha="center", fontsize=7, color=INK)
    ax.set_xticks(list(x)); ax.set_xticklabels([f"{int(v):,}" for v in ramp.target_msg_s])
    ax.set_yscale("log"); ax.set_xlabel("Offered load (msg/s), 40 s runs, InfluxDB at 0.2 CPU")
    ax.set_ylabel("Device → Telegraf latency (s, log)"); ax.legend(loc="upper left")
    ax.set_title("Throttled sink: latency grows long before any loss", color=INK, fontsize=10)
    fig.tight_layout(); fig.savefig(os.path.join(PLOTS, "d2_throttled_ramp.png")); plt.close(fig)

# ---------- d3: the cures compared (horizontal bars, one per run) ----------
order = [("D2_baseline_burst70", "4,000/s, 70 s burst, default Telegraf"),
         ("D1_sustained_4000", "4,000/s, 120 s, default Telegraf"),
         ("D3_bufonly_sustained120", "4,000/s, 120 s, buffer limit 100k only"),
         ("D4_bigbuf_burst70", "4,000/s, 70 s burst, big buffer + read-ahead"),
         ("D5_bigbuf_sustained120", "4,000/s, 120 s, big buffer + read-ahead"),
         ("D7_bigbuf_sustained300", "4,000/s, 300 s, big buffer + read-ahead"),
         ("D10_baseline_burst30_6000", "6,000/s, 30 s burst, default Telegraf"),
         ("D8_bigbuf_burst30_6000", "6,000/s, 30 s burst, big buffer + read-ahead"),
         ("D9_bigbuf_sustained180_6000", "6,000/s, 180 s, big buffer + read-ahead"),
         ("D6_edge_agg1s_120", "4,000 samples/s, 120 s, edge 1 s mean (10 msg/s)")]
order = [(l, n) for l, n in order if l in runs]
if order:
    C = T.set_index("label").loc[[l for l, _ in order]]
    fig, ax = plt.subplots(figsize=(7.2, 3.9))
    y = np.arange(len(order))[::-1]
    colors = [AQUA if "agg" in l else (BLUE if v >= 0.9995 else ORANGE) for (l, _), v in zip(order, C.received_over_sent)]
    ax.barh(y, C.received_over_sent, color=colors, height=0.62)
    for yi, (l, _), r in zip(y, order, C.itertuples()):
        ax.annotate(f"{r.received_over_sent:.3f}   (max end-to-end latency {r.e2e_max_s:.1f} s)", (r.received_over_sent, yi),
                    xytext=(4, 0), textcoords="offset points", va="center", fontsize=7.5, color=INK)
    ax.set_yticks(y); ax.set_yticklabels([n for _, n in order], fontsize=8)
    ax.set_xlim(0, 1.6); ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0]); ax.set_xlabel("Messages delivered (stored / sent)")
    ax.set_title("Bigger buffer vs edge aggregation (InfluxDB limited to 0.2 CPU)", color=INK, fontsize=10)
    ax.grid(axis="y", visible=False)
    fig.tight_layout(); fig.savefig(os.path.join(PLOTS, "d3_cures_compared.png")); plt.close(fig)

# ---------- d4: big buffer, burst vs sustained: Telegraf buffer and drops over time ----------
pairs = [(l, n, c) for l, n, c in [("D8_bigbuf_burst30_6000", "6,000/s, 30 s burst", BLUE), ("D9_bigbuf_sustained180_6000", "6,000/s, 180 s sustained", ORANGE)] if l in runs]
if pairs:
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.0))
    for lab, name, color in pairs:
        R = load(lab)
        bt, bv = tseries(R["ti"], "internal_write", "buffer_size")
        dr = R["b"][R["b"].counter == "publish/messages/dropped"].sort_values("t")
        axes[0].plot(bt, bv / 1000, color=color, label=name)
        axes[1].plot(dr.t, (dr.value - dr.value.iloc[0]) / 1000, color=color, label=name, drawstyle="steps-post")
    axes[0].axhline(100, color=INK2, lw=1, ls="--"); axes[0].annotate("buffer limit 100,000", (0, 100), xytext=(2, -11),
                                                                     textcoords="offset points", fontsize=8, color=INK2)
    axes[0].set_ylabel("Telegraf buffer (thousand metrics)"); axes[0].set_xlabel("Seconds since run start")
    axes[1].set_ylabel("Dropped by Mosquitto (thousands)"); axes[1].set_xlabel("Seconds since run start")
    axes[0].legend(loc="center right", fontsize=8)
    axes[0].set_title("Big Telegraf buffer fills...", color=INK, fontsize=10); axes[1].set_title("...then the broker drops again", color=INK, fontsize=10)
    fig.tight_layout(); fig.savefig(os.path.join(PLOTS, "d4_bigbuffer_burst_vs_sustained.png")); plt.close(fig)
print("plots ->", PLOTS)
