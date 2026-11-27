"""Score the detector on the real ESP32 fault session.

usage: python partC/score_real.py [session_dir]   (default real_session)
reads  partC/real_session/labels.csv (from fault_session.py) and the esp-01 telemetry
       plus the live detector's flags (measurement "scored") from InfluxDB
writes partC/real_session/{telemetry.csv, scores_*.csv, summary.txt} and partC/plots/c4_real_session.png

Scoring (event level, like detect.score):
  - a fault event is DETECTED if any flag falls inside [start - TOL, end + TOL]
  - a flag is a TRUE POSITIVE if it is inside a fault window (+/- TOL) or a recovery window;
    recovery = sensor settling after a fault (e.g. cooling after the heat), so flags there are
    neither hits nor false alarms and are reported separately
  - any other flag (quiet periods and unlabeled gaps between steps) is a FALSE POSITIVE
TOL = 1 s, for human reaction time when pressing Enter.
"""
import io, os, sys, urllib.request
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from detect import Detector, METHODS                       # noqa: E402

S = os.path.join(HERE, sys.argv[1] if len(sys.argv) > 1 else "real_session")
TOL_MS = 1000
LOCKED = dict(win=60, z_thresh=5.0, roc_max=5.0, flat_run=8, flat_eps=1e-3, mad_floor=0.13)


def flux(q):
    req = urllib.request.Request("http://localhost:8086/api/v2/query?org=course", data=q.encode(),
                                 headers={"Authorization": "Token lab-token-not-a-secret",
                                          "Content-Type": "application/vnd.flux", "Accept": "application/csv"})
    return pd.read_csv(io.StringIO(urllib.request.urlopen(req).read().decode()))


L = pd.read_csv(os.path.join(S, "labels.csv"))
t0, t1 = L.start_ms.min() - 60_000, L.end_ms.max() + 5_000      # 60 s warm-up before the session
rng = f'range(start: time(v: {t0 * 1_000_000}), stop: time(v: {t1 * 1_000_000}))'
tel = flux(f'from(bucket:"telemetry") |> {rng} |> filter(fn:(r)=>r._measurement=="telemetry" and r.device=="esp-01" '
           f'and (r._field=="t_ms" or r._field=="value" or r._field=="seq" or r._field=="mv")) '
           f'|> pivot(rowKey:["_time"],columnKey:["_field"],valueColumn:"_value") |> keep(columns:["t_ms","seq","value","mv"])')
tel = tel[["t_ms", "seq", "value", "mv"]].astype({"t_ms": np.int64, "seq": int}).sort_values("t_ms").reset_index(drop=True)
live = flux(f'from(bucket:"telemetry") |> {rng} |> filter(fn:(r)=>r._measurement=="scored" and r.device=="esp-01" '
            f'and (r._field=="t_ms" or r._field=="anomaly" or r._field=="reasons")) '
            f'|> pivot(rowKey:["_time"],columnKey:["_field"],valueColumn:"_value") |> keep(columns:["t_ms","anomaly","reasons"])')
live = live[["t_ms", "anomaly", "reasons"]].astype({"t_ms": np.int64}).drop_duplicates("t_ms")
tel = tel.merge(live.rename(columns={"anomaly": "live_anomaly", "reasons": "live_reasons"}), on="t_ms", how="left")
tel.to_csv(os.path.join(S, "telemetry.csv"), index=False)

seq_gaps = int((tel.seq.diff().dropna() != 1).sum())
in_session = (tel.t_ms >= L.start_ms.min()) & (tel.t_ms <= L.end_ms.max())


def label_samples(t):
    kind = np.full(len(t), "gap", dtype=object); event = np.full(len(t), "", dtype=object)
    # priority where windows overlap: fault (with tolerance) > recovery > quiet
    for k in ("fault", "recovery", "quiet"):
        for _, r in L[L.kind == k].iterrows():
            lo, hi = (r.start_ms - TOL_MS, r.end_ms + TOL_MS) if k == "fault" else (r.start_ms, r.end_ms)
            free = (t >= lo) & (t <= hi) & (kind == "gap")
            kind[free] = k; event[free] = r.event
    return kind, event


tel["kind"], tel["event"] = label_samples(tel.t_ms.values)


def evaluate(flags):
    f = flags.astype(bool) & in_session.values
    k = tel.kind.values
    faults = L[L.kind == "fault"].event.tolist()
    det = {e: bool((f & (tel.event.values == e)).any()) for e in faults}
    tp = int((f & (k == "fault")).sum()); rec = int((f & (k == "recovery")).sum())
    fp_quiet = int((f & (k == "quiet")).sum()); fp_gap = int((f & (k == "gap")).sum())
    fp = fp_quiet + fp_gap
    quiet_min = ((k == "quiet") | (k == "gap"))[in_session.values].sum() / 600
    return dict(recall=np.mean(list(det.values())), precision=tp / max(1, tp + fp), tp=tp, fp=fp,
                fp_quiet=fp_quiet, fp_gap=fp_gap, flags_in_recovery=rec,
                false_alarm_samples_per_min=fp / max(1e-9, quiet_min), **{f"det_{e}": v for e, v in det.items()})


def replay(**kw):
    p = {**LOCKED, **kw}
    det = Detector(win=p["win"], z_thresh=p["z_thresh"], roc_max=p["roc_max"], flat_run=p["flat_run"],
                   flat_eps=p["flat_eps"], methods=p.get("methods", METHODS), mad_floor=p["mad_floor"])
    return pd.DataFrame([det.update(float(v)) for v in tel.value])


out = []
# 1. what the live detector actually did (locked parameters)
live_flags = tel.live_anomaly.fillna(0).values
out.append(dict(config="LIVE run (z=5, mad_floor=0.13)", **evaluate(live_flags)))
# 2. offline replay with the locked parameters (should match the live run)
R = replay()
tel["replay_anomaly"], tel["replay_reasons"] = R.anomaly.values, R.reasons.values
out.append(dict(config="replay, locked params", **evaluate(R.anomaly.values)))
# 3. original detector (no MAD floor) on the same data
for z in (3, 4, 5, 8):
    out.append(dict(config=f"original (no floor) z={z}", **evaluate(replay(z_thresh=z, mad_floor=0.0).anomaly.values)))
# 4. z sweep with the floor
for z in (3, 4, 5, 6, 8, 10, 15):
    out.append(dict(config=f"floor 0.13, z={z}", **evaluate(replay(z_thresh=z).anomaly.values)))
# 5. per-method contribution with the locked parameters
for m in METHODS:
    out.append(dict(config=f"only {m}", **evaluate(replay(methods=(m,)).anomaly.values)))
    out.append(dict(config=f"all but {m}", **evaluate(replay(methods=tuple(x for x in METHODS if x != m)).anomaly.values)))
O = pd.DataFrame(out)
O.to_csv(os.path.join(S, "scores.csv"), index=False)
tel.to_csv(os.path.join(S, "telemetry.csv"), index=False)

pd.set_option("display.width", 250, "display.max_columns", 30)
txt = [f"samples={len(tel)} (seq gaps: {seq_gaps}); session {pd.to_datetime(L.start_ms.min(), unit='ms')} - "
       f"{pd.to_datetime(L.end_ms.max(), unit='ms')} UTC; live/replay flag agreement on session samples: "
       f"{(tel.live_anomaly.fillna(-1)[in_session] == tel.replay_anomaly[in_session]).mean():.4f}",
       O.round(3).to_string(index=False)]
# which methods fired in each labeled window (live run)
fired = tel[in_session & (tel.live_anomaly == 1)].groupby(["kind", "event"]).live_reasons.apply(
    lambda s: pd.Series(",".join(s).split(",")).value_counts().to_dict())
txt.append("live flags by window and reason:\n" + fired.to_string())
gap_flags = tel[in_session & (tel.live_anomaly == 1) & (tel.kind.isin(["gap", "quiet"]))]
txt.append("false-alarm flags (time UTC, value, reasons):\n" +
           gap_flags.assign(ts=pd.to_datetime(gap_flags.t_ms, unit="ms").dt.strftime("%H:%M:%S.%f").str[:-3])
           [["ts", "value", "live_reasons", "event", "kind"]].to_string(index=False))
open(os.path.join(S, "summary.txt"), "w").write("\n\n".join(txt))
print("\n\n".join(txt))

# plot: the session with labels and live flags
BLUE, ORANGE, AQUA, INK, INK2 = "#257de0", "#f47230", "#00b894", "#191919", "#666666"
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
                     "font.size": 10, "axes.grid": True, "grid.color": "#e5e5e5", "axes.spines.top": False,
                     "axes.spines.right": False, "savefig.dpi": 200, "legend.frameon": False})
x = (tel.t_ms - L.start_ms.min()) / 1000
fig, ax = plt.subplots(figsize=(7.4, 3.4))
for _, r in L.iterrows():
    if r.kind == "quiet":
        continue
    a, b = (r.start_ms - L.start_ms.min()) / 1000, (r.end_ms - L.start_ms.min()) / 1000
    ax.axvspan(a, b, color=ORANGE if r.kind == "fault" else INK2, alpha=0.18 if r.kind == "fault" else 0.08, lw=0)
    if r.kind == "fault":
        ax.annotate(r.event.replace("_", " "), ((a + b) / 2, 5 if "dropout" in r.event else 36), ha="center", va="center", fontsize=7, color=INK, rotation=90 if "dropout" in r.event else 0)
ax.plot(x, tel.value, color=BLUE, lw=0.8, label="esp-01 temperature")
f = tel.live_anomaly == 1
ax.scatter(x[f], tel.value[f], color=INK, s=6, zorder=3, label="flagged live (z=5, floor 0.13)")
ax.set_xlim(x[in_session].min() - 5, x[in_session].max() + 5); ax.set_ylim(-45, 40)
ax.set_xlabel("Seconds since session start"); ax.set_ylabel("Temperature (°C)")
ax.set_title("Real fault session (orange = labeled fault, grey = recovery)", color=INK, fontsize=10)
ax.legend(loc="lower left", fontsize=8)
fig.tight_layout(); fig.savefig(os.path.join(HERE, "plots", f"c4_{os.path.basename(S)}.png")); plt.close(fig)


# ---------- label timing check: when did each fault physically start? ----------
# Uses only the raw temperature, not the detector:
#   dropouts and stuck: first OPEN-CIRCUIT reading (below 0 C; an unplugged thermistor reads
#     -31.6 C here) in the 20 s before the Enter press
#   heat: first reading more than 1.0 C (about 5x the quiet noise std) above the median of
#     the labeled quiet baseline that ended just before the heat step
base_med = tel[tel.event == "baseline"].value.median()
on = []
prev_end = 0
for _, r in L[L.kind == "fault"].sort_values("start_ms").iterrows():
    # search back at most 20 s, and never past the end of the previous fault
    w = tel[(tel.t_ms >= max(r.start_ms - 20_000, prev_end + 1)) & (tel.t_ms <= r.end_ms)]
    prev_end = int(r.end_ms)
    hit = w[w.value < 0] if r.event != "heat" else w[w.value > base_med + 1.0]
    onset = min(int(hit.t_ms.iloc[0]), int(r.start_ms)) if len(hit) else int(r.start_ms)
    on.append(dict(event=r.event, press_ms=int(r.start_ms), onset_ms=onset,
                   onset_before_press_s=round((r.start_ms - onset) / 1000, 1)))
ON = pd.DataFrame(on)
ON.to_csv(os.path.join(S, "fault_onsets.csv"), index=False)
print("\nphysical onset vs Enter press:\n" + ON[["event", "onset_before_press_s"]].to_string(index=False))

# sensitivity check: same scoring with each fault window starting at the measured onset
L2 = L.copy()
for _, o in ON.iterrows():
    L2.loc[L2.event == o.event, "start_ms"] = o.onset_ms
L_orig, L = L, L2
tel["kind"], tel["event"] = label_samples(tel.t_ms.values)
O2 = pd.DataFrame([dict(config="LIVE run, onset-corrected labels", **evaluate(live_flags)),
                   dict(config="original (no floor) z=5, onset-corrected", **evaluate(replay(z_thresh=5, mad_floor=0.0).anomaly.values))]
                  + [dict(config=f"floor 0.13, z={z}, onset-corrected", **evaluate(replay(z_thresh=z).anomaly.values)) for z in (3, 4, 5, 6, 8, 10)])
O2.to_csv(os.path.join(S, "scores_onset_corrected.csv"), index=False)
print("\n" + O2.round(3).to_string(index=False))
left = tel[in_session & (tel.live_anomaly == 1) & tel.kind.isin(["gap", "quiet"])]
print("\nremaining false-alarm flags after correction:\n" +
      left.assign(ts=pd.to_datetime(left.t_ms, unit="ms").dt.strftime("%H:%M:%S.%f").str[:-3])[["ts", "value", "live_reasons", "event", "kind"]].to_string(index=False))
quiet_min = ((tel.kind == "quiet") & in_session).sum() / 600
print(f"\nlabeled quiet time: {quiet_min:.1f} min")
L = L_orig
