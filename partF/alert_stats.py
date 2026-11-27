"""Part F (S3) numbers: alert-level behaviour of the detector at each z, from saved data only.

usage: python partF/alert_stats.py
reads  partC/results/esp_calibration_quiet_and_pinch.csv (quiet calibration data, before any test)
       partC/real_session/telemetry.csv            (session 1, labels from Enter presses)
       partC/real_session2_corrected/telemetry.csv (session 2, countdown labels + reported extra pull)
       partC/results/z_sweep_mean_10_seeds.csv     (synthetic)
writes partF/alert_stats.csv

An ALERT is what an operator sees: Grafana fires when any sample in the last 30 s is flagged.
So flags closer than 30 s together count as ONE alert episode. A FALSE alert is an episode that
starts in labeled quiet time (nothing touched). Detection delay = first flag after the fault's
labeled start (session 2, whose labels are within 0.1 s of the physical onset).
"""
import os, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from detect import Detector                                    # noqa: E402

ZS = [3, 4, 5, 6, 8, 10]
FLOORS = [0.0, 0.13]
EPISODE_GAP_MS = 30_000


def replay(values, z, floor):
    det = Detector(win=60, z_thresh=z, roc_max=5.0, mad_floor=floor)
    return np.array([det.update(float(v))["anomaly"] for v in values])


def false_alert_time(flags, quiet):
    """share of untouched time during which the alert is wrongly on: a flag raised in quiet time keeps
    the alert on for the next 30 s (300 samples at 10 Hz), like the Grafana rule."""
    q = (flags.astype(bool) & quiet).astype(int)
    on = pd.Series(q).rolling(300, min_periods=1).max().values.astype(bool)
    return float((on & quiet).sum() / max(1, quiet.sum()))


def episodes(t_ms, flags):
    """start times of alert episodes: a flag more than 30 s after the previous flag starts a new one."""
    ts = t_ms[flags.astype(bool)]
    starts, last = [], None
    for t in ts:
        if last is None or t - last > EPISODE_GAP_MS:
            starts.append(t)
        last = t
    return np.array(starts)


rows = []
# 1. calibration data: 8.6 min untouched + one pinch (09:39:35-09:41:30 UTC)
cal = pd.read_csv(os.path.join(ROOT, "partC/results/esp_calibration_quiet_and_pinch.csv"))
ts = pd.to_datetime(cal.t_ms, unit="ms")
pinch = (ts >= "2026-11-27 09:39:35") & (ts <= "2026-11-27 09:41:30")
for floor in FLOORS:
    for z in ZS:
        f = replay(cal.value, z, floor)
        ep = episodes(cal.t_ms.values, f & ~pinch.values)
        rows.append(dict(data="calibration (quiet)", floor=floor, z=z, quiet_min=(~pinch).sum() / 600,
                         false_flag_samples=int((f & ~pinch.values).sum()), false_alert_episodes=len(ep),
                         false_alert_time_share=false_alert_time(f, ~pinch.values),
                         pinch_detected=bool((f & pinch.values).any())))

# 2. the two real fault sessions
for name, path in [("session 1", "partC/real_session/telemetry.csv"),
                   ("session 2 (corrected)", "partC/real_session2_corrected/telemetry.csv")]:
    T = pd.read_csv(os.path.join(ROOT, path))
    kind = T.kind.fillna("gap").values
    quiet = kind == "quiet"
    faults = T[kind == "fault"].groupby("event").t_ms.agg(["min", "max"])
    for floor in FLOORS:
        for z in ZS:
            f = replay(T.value, z, floor)
            ep = episodes(T.t_ms.values, f)
            ep_kind = pd.Series(ep).map(lambda t: kind[np.searchsorted(T.t_ms.values, t)])
            det = {e: bool(f[(T.event.values == e) & (kind == "fault")].any()) for e in faults.index}
            delays = []
            for e, (a, b) in faults.iterrows():
                hit = T.t_ms.values[(T.t_ms.values >= a) & (T.t_ms.values <= b) & f.astype(bool)]
                if len(hit) and name.startswith("session 2"):   # only session 2 labels match the physical onset (<= 0.1 s)
                    delays.append((hit[0] - (a + 1000)) / 1000)   # fault window includes a 1 s tolerance before
            rows.append(dict(data=name, floor=floor, z=z, quiet_min=quiet.sum() / 600,
                             false_flag_samples=int((f & quiet).sum()),
                             false_alert_episodes=int((ep_kind == "quiet").sum()),
                             false_alert_time_share=false_alert_time(f, quiet),
                             faults_detected=f"{sum(det.values())}/{len(det)}",
                             median_detection_delay_s=float(np.median(delays)) if delays else np.nan,
                             max_detection_delay_s=float(np.max(delays)) if delays else np.nan))
R = pd.DataFrame(rows)
R.to_csv(os.path.join(HERE, "alert_stats.csv"), index=False)
pd.set_option("display.width", 250, "display.max_columns", 20)
print(R.round(2).to_string(index=False))

# totals across all untouched time (calibration quiet + labeled quiet in both sessions)
R["false_alert_min"] = R.false_alert_time_share * R.quiet_min
tot = R.groupby(["floor", "z"]).agg(quiet_min=("quiet_min", "sum"), false_flag_samples=("false_flag_samples", "sum"),
                                     false_alert_episodes=("false_alert_episodes", "sum"),
                                     false_alert_min=("false_alert_min", "sum")).reset_index()
tot["false_alert_time_share"] = tot.false_alert_min / tot.quiet_min
tot["false_alerts_per_hour"] = tot.false_alert_episodes / tot.quiet_min * 60
tot.to_csv(os.path.join(HERE, "alert_stats_totals.csv"), index=False)
print("\nTotals over all untouched time:\n" + tot.round(2).to_string(index=False))
syn = pd.read_csv(os.path.join(ROOT, "partC/results/z_sweep_mean_10_seeds.csv"))
print("\nSynthetic, mean of 10 seeds:\n" + syn[["z", "precision_mean", "recall_mean", "recall_min", "fp_mean"]].round(3).to_string(index=False))
