"""Part C offline evaluation on the synthetic signal (detect.synth).

usage: python partC/evaluate_c.py
writes partC/results/*.csv and partC/plots/*.png

1. z sweep: precision / recall / false positives for z = 2.5 ... 8 (seed 0, the
   handout's signal) and the mean over seeds 0-9 (same faults, different noise).
2. Per-method contribution: which of the four fault events is detected with all
   methods, with each method alone, and with each method removed.
3. Flatline check: largest |z| and |ewma_z| inside the flatline window, to show
   the spike and shift methods have nothing to trigger on.
"""
import os, sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from detect import Detector, METHODS, synth, score          # noqa: E402

RES = os.path.join(HERE, "results"); PLOTS = os.path.join(HERE, "plots")
os.makedirs(RES, exist_ok=True); os.makedirs(PLOTS, exist_ok=True)
EVENTS = {"spike burst": (700, 704), "level shift": (1100, 1299), "flatline": (1600, 1614), "single jump": (1800, 1800)}
TOL = 3                                     # same matching tolerance as detect.score
ROC = 5.0                                   # detect.py default --roc


def run(x, z=4.0, methods=METHODS):
    det = Detector(win=60, z_thresh=z, roc_max=ROC, methods=methods)
    out = [det.update(float(v)) for v in x]
    return pd.DataFrame(out)


def per_event(pred):
    return {name: bool(pred[max(0, s - TOL):e + TOL + 1].any()) for name, (s, e) in EVENTS.items()}


# ---------- 1. z sweep ----------
zs = [2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 7, 8, 10, 12, 15, 20, 30]
rows = []
for seed in range(10):
    _, x, truth = synth(seed=seed)
    for z in zs:
        pred = run(x, z).anomaly.values
        p, r, nev, tp, fp = score(pred, truth)
        rows.append(dict(seed=seed, z=z, precision=p, recall=r, tp=tp, fp=fp, flags=int(pred.sum()),
                         **{f"det_{k}": v for k, v in per_event(pred).items()}))
S = pd.DataFrame(rows)
S.to_csv(os.path.join(RES, "z_sweep_all_seeds.csv"), index=False)
seed0 = S[S.seed == 0].drop(columns="seed")
seed0.to_csv(os.path.join(RES, "z_sweep_seed0.csv"), index=False)
mean = S.groupby("z")[["precision", "recall", "fp", "tp"]].agg(["mean", "min", "max"])
mean.columns = [f"{a}_{b}" for a, b in mean.columns]
mean.reset_index().to_csv(os.path.join(RES, "z_sweep_mean_10_seeds.csv"), index=False)
print("== z sweep, seed 0 (the handout's signal)")
print(seed0[["z", "precision", "recall", "tp", "fp", "flags"]].round(3).to_string(index=False))
print("\n== z sweep, 10 seeds: mean (min-max)")
print(mean[["precision_mean", "precision_min", "precision_max", "recall_mean", "recall_min", "fp_mean"]].round(3))

# ---------- 2. per-method contribution (seed 0, z = 5 and z = 4) ----------
_, x, truth = synth(seed=0)
cfgs = [("all four", METHODS)] + [(f"only {m}", (m,)) for m in METHODS] + \
       [(f"all but {m}", tuple(k for k in METHODS if k != m)) for m in METHODS]
crow = []
for z in (4.0, 5.0):
    for name, meth in cfgs:
        pred = run(x, z, meth).anomaly.values
        p, r, nev, tp, fp = score(pred, truth)
        crow.append(dict(z=z, config=name, recall=r, precision=p, fp=fp, **per_event(pred)))
C = pd.DataFrame(crow)
C.to_csv(os.path.join(RES, "method_contribution.csv"), index=False)
print("\n== per-method contribution (seed 0): is each fault event detected?")
print(C.round(2).to_string(index=False))

# which methods fire inside each event, all methods on, z = 5
D = run(x, 5.0)
fired = {}
for name, (s, e) in EVENTS.items():
    rs = ",".join(D.reasons.iloc[s:e + TOL + 1]).split(",")
    fired[name] = {m: rs.count(m) for m in METHODS}
F = pd.DataFrame(fired).T
F.to_csv(os.path.join(RES, "methods_firing_per_event_z5.csv"))
print("\n== flags per method inside each event window (z = 5, all methods on)")
print(F)

# ---------- 3. flatline: what do the z-score and EWMA see? ----------
s, e = EVENTS["flatline"]
fl = D.iloc[s:e + 1]
print(f"\n== inside the flatline (samples {s}-{e}): max |z| = {fl.z.abs().max():.2f}, "
      f"max |ewma_z| = {fl.ewma_z.abs().max():.2f}  (threshold 5)")
pd.DataFrame([dict(max_abs_z=fl.z.abs().max(), max_abs_ewma_z=fl.ewma_z.abs().max())]).to_csv(
    os.path.join(RES, "flatline_scores.csv"), index=False)

# ---------- plots ----------
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e5e5e5"
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
                     "font.size": 10, "axes.grid": True, "grid.color": GRID, "axes.spines.top": False,
                     "axes.spines.right": False, "lines.linewidth": 2, "legend.frameon": False, "savefig.dpi": 200,
                     "axes.edgecolor": INK2, "xtick.color": INK2, "ytick.color": INK2})

# c1: precision and recall vs z (seed 0 lines; 10-seed band)
fig, ax = plt.subplots(figsize=(5.6, 3.4))
for col, color, mk, lab in [("precision", BLUE, "o", "precision"), ("recall", ORANGE, "s", "recall")]:
    ax.fill_between(mean.index, mean[f"{col}_min"], mean[f"{col}_max"], color=color, alpha=0.15, lw=0)
    ax.plot(seed0.z, seed0[col], color=color, marker=mk, label=f"{lab} (seed 0)")
for z in (3, 4, 5):
    v = seed0[seed0.z == z].precision.iloc[0]
    ax.annotate(f"{v:.2f}", (z, v), xytext=(0, -14), textcoords="offset points", ha="center", fontsize=8, color=INK)
ax.set_ylim(0, 1.05); ax.set_xlabel("z threshold"); ax.set_ylabel("Event-level score")
ax.set_title("Precision and recall vs threshold (band = range over 10 seeds)", color=INK, fontsize=10)
ax.legend(loc="lower right")
fig.tight_layout(); fig.savefig(os.path.join(PLOTS, "c1_precision_recall_vs_z.png")); plt.close(fig)

# c2: precision-recall trade-off, one point per z (seed 0 and 10-seed mean)
fig, ax = plt.subplots(figsize=(4.6, 3.6))
m = mean.reset_index()
ax.plot(m.recall_mean, m.precision_mean, color=BLUE, marker="o", label="mean of 10 seeds")
ax.plot(seed0.recall, seed0.precision, color=ORANGE, marker="s", ls="none", label="seed 0")
for _, r in m.iterrows():
    if r.z not in (2.5, 3, 4, 5, 6, 8, 12, 15, 20):
        continue
    on_right = r.recall_mean > 0.99 and r.precision_mean < 0.99
    ax.annotate(f"z={r.z:g}", (r.recall_mean, r.precision_mean), xytext=(-8, 0) if on_right else (0, -13),
                textcoords="offset points", fontsize=7, color=INK, va="center", ha="right" if on_right else "center")
ax.set_xlim(0.6, 1.03); ax.set_ylim(0.3, 1.05); ax.set_xlabel("Recall (events detected; axis starts at 0.6)"); ax.set_ylabel("Precision")
ax.set_title("Precision-recall trade-off (one point per z)", color=INK, fontsize=10); ax.legend(loc="lower left")
fig.tight_layout(); fig.savefig(os.path.join(PLOTS, "c2_pr_tradeoff.png")); plt.close(fig)

# c3: the synthetic signal with the flags, and the z-scores during the flatline
t = np.arange(len(x))
fig, axes = plt.subplots(2, 1, figsize=(7.2, 4.4), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
ax = axes[0]
for name, (s0, e0) in EVENTS.items():
    ax.axvspan(s0 - 0.5, e0 + 0.5, color=ORANGE, alpha=0.18, lw=0)
    ax.annotate(name, ((s0 + e0) / 2, 40), ha="center", fontsize=8, color=INK)
ax.plot(t, x, color=BLUE, lw=0.8, label="value")
fl_idx = np.flatnonzero(D.anomaly.values)
ax.scatter(fl_idx, x[fl_idx], color=INK, s=8, zorder=3, label="flagged (z=5)")
ax.set_ylabel("Value"); ax.set_ylim(15, 43); ax.legend(loc="lower left", fontsize=8, ncol=2)
ax.set_title("Synthetic signal (seed 0): shaded = injected faults", color=INK, fontsize=10)
ax = axes[1]
ax.plot(t, D.z.abs().clip(upper=20), color=BLUE, lw=0.8, label="|robust z| (clipped at 20)")
ax.plot(t, D.ewma_z.abs().clip(upper=20), color=ORANGE, lw=0.8, label="|EWMA z|")
ax.axhline(5, color=INK2, lw=1, ls="--"); ax.axvspan(1599.5, 1614.5, color=INK2, alpha=0.15, lw=0)
ax.set_ylabel("Score"); ax.set_xlabel("Sample"); ax.legend(loc="upper left", fontsize=8, ncol=2)
fig.tight_layout(); fig.savefig(os.path.join(PLOTS, "c3_signal_and_scores.png")); plt.close(fig)
print("plots ->", PLOTS)
