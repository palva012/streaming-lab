# Part C notes (2026-11-27)

## detect.py changes (original kept as partC/detect_original.py)
- --no-spike / --no-shift / --no-jump / --no-flat switch a method off (state still updates, no flags).
- live mode: one Detector per device (original shared one Detector across all devices).
- --flat-run, --flat-eps, --mad-floor on the command line. --mad-floor default 0 = original behaviour.
- Check: replay z=3/4/5 gives precision 0.57/0.80/0.95, recall 1.00 (same as original and handout).

## Offline results (partC/evaluate_c.py -> results/, plots/)
- z sweep seed 0: precision 0.44 (z2.5), 0.57 (3), 0.80 (4), 0.95 (5), 1.00 (5.5-30); recall 1.00 up to z=10,
  0.75 from z=12 (level shift missed). 10 seeds: precision 0.56 (3), 0.73 (4), 0.82 (5), 0.93 (6), 1.00 (8);
  recall 1.00 up to z=10, mean 0.95 at 12, 0.825 at 15, 0.75 at 20+.
- Per method (seed 0, z=5): only spike catches spike burst, level shift, jump (recall 0.75); only shift
  catches nothing at z=5 (at z=4 it catches spike, shift, jump with 0 FP); only jump: spike burst + jump;
  only flatline: flatline. Removing flatline drops recall to 0.75 (flatline missed). All false positives
  come from the spike (robust z) method (z=4: all-but-spike has 0 FP, recall 1.00).
- Flatline invisible to z-score and EWMA: inside samples 1600-1614, max |z| = 1.17, max |ewma_z| = 0.90
  vs threshold 5.

## Real ESP32 noise (calibration data, before the fault demo)
- results/esp_calibration_quiet_and_pinch.csv: 09:36:30-09:47 UTC, 8.6 min quiet + one finger pinch at 09:39:40
  (23.6 -> 32.2 C).
- Quiet noise: std 0.19 C but rolling MAD only ~0.03 C (ADC sits on nearly the same value, then dips 0.15-0.8 C,
  probably WiFi-related ADC noise). Robust z = 0.6745*dev/MAD explodes: original detector, z=5 -> 555
  false-alarm samples in 8.6 quiet min (z=10 still ~300).
- Fix chosen on this calibration data only: --mad-floor 0.13 (= 0.6745 * 0.19 C quiet std). z=5 -> 0 false
  alarms in 8.6 quiet min, pinch still flagged (31 samples).
- Live demo parameters LOCKED before the fault session: z=5, mad_floor=0.13, roc=5, win=60, flat_run=8,
  flat_eps=1e-3. Live detector log: partC/live_detect.log.

## Grafana
- Dashboard: red dots = flagged samples (scored measurement) on the value panel; stat panel "Anomaly flags in
  the last 60 s". Alert rule "Anomaly flagged by detect.py" (folder lab-alerts, group lab-detection, every 10 s,
  fires when sum(anomaly) over 30 s > 0). Rule JSON: grafana/alerting/anomaly_rule.json.

## Real fault session (partC/real_session/, score_real.py, plot c4_real_session.png)
- Session 10:00:48-10:09:13 UTC, 5,699 samples at 10 Hz, 0 seq gaps. Live detector flags = offline replay
  with the locked parameters (agreement 1.0000), so the replay reproduces the live run exactly.
- Faults (labels from Enter presses): heat (pinch 32 s), 3 dropouts (leg lifted ~0.5 s), stuck (leg out 31 s).
  An unplugged thermistor reads -31.56 C (142 mV): the ESP32 ADC does not read below ~140 mV, so the
  firmware's -40 C open-circuit clamp never triggers. Still an impossible value for a room.
- Locked params (z=5, floor 0.13), strict labels: recall 1.00 (5/5 faults), precision 0.72 (380 TP, 146 FP);
  only 1 FP in 4.5 min of labeled quiet time, 145 FP in the unlabeled gaps between steps.
- Physical onset vs Enter press (raw-signal rule: first reading < 0 C for dropouts/stuck; > baseline + 1 C
  for heat): heat 3.3 s early, dropout_1 9.5 s, dropout_2 0.0 s, dropout_3 0.1 s, stuck 2.8 s.
  With fault windows starting at the measured onset: recall 1.00, precision 0.88 (463 TP, 63 FP).
  Remaining 62 gap FPs = sensor handling just before a fault (fingers warming it 25 -> 31 C, contact
  noise); 1 FP (10:06:37, spike) in labeled quiet time.
- Same data, original detector (no MAD floor) z=5: precision 0.61 (onset-corrected), 203 FP samples in the
  4.5 min of labeled quiet (vs 1 with the floor). z sweep with floor (onset-corrected): precision 0.78 (z3),
  0.86 (z4), 0.88 (z5), 0.90 (z6), 0.93 (z8), 0.96 (z10); recall 1.00 for all. Strict labels: z=10 and
  z=15 miss dropout_1 (recall 0.80).
- Per method (locked params, strict labels): only spike: recall 1.00, precision 0.39. Only shift: nothing
  (EWMA never fires at z=5, same as synthetic). Only jump: recall 0.80 (misses dropout_1). Only flatline:
  recall 0.40 (catches stuck and dropout_3 = the reading sat at -31.56 C for >= 8 samples).
- Real vs synthetic flatline: a real unplugged sensor drops to an impossible value, so the z-score and jump
  gate also catch it (stuck: 41 spike, 277 flatline flags). The synthetic flatline holds the LAST GOOD
  value, which only the flatline gate can see. The "invisible to z/EWMA" finding applies to a sensor that
  freezes at a plausible value.
- Grafana alert history: Alerting at 02:03:00 PST (38 flags, 7 s after the heat press) -> Normal 02:03:40;
  Alerting 02:05:40 (54 flags) -> Normal 02:08:40. Also 01:54:20-01:55:20 (before the session).
- Screenshot: ~/Desktop/step3_1.png (whole session on the dashboard; crop out terminal and bookmarks bar).

## Real fault session 2 (partC/real_session2/, real_session2_corrected/, plot c4_real_session2_corrected.png)
- Improved protocol: the script counts 3-2-1-NOW and records NOW itself (no late Enter presses); dropouts and
  stuck made by pulling the 3V3 jumper at the ESP32 end (no finger heat on the bead). Detector parameters
  unchanged (z=5, floor 0.13, locked before session 1). Session 10:25:00-10:32:44 UTC, 5,290 samples, 0 seq gaps.
- Operator error, reported by Pranav: one extra 3V3 pull right after dropout_1. Found in the data as the
  open-circuit episode 02:29:46.333-02:29:50.133 PST, inside the quiet_dropout_1 window. Two scorings:
  * as recorded (real_session2/labels.csv untouched): recall 1.00 (5/5), precision 0.82 (280 TP, 61 FP);
    all 61 FP are inside quiet_dropout_1 = the extra pull and its settling.
  * corrected (real_session2_corrected/labels.csv adds dropout_extra + 3 s recovery, like other dropouts):
    recall 1.00 (6/6), precision 1.00 (321 TP, 0 FP), 0 false alarms in 4.5 min of quiet; 34 flags in
    recovery windows (20 in the 3 s after the extra pull, 14 after the stuck sensor): the 60-sample window
    still holds the -31.6 C readings for a moment after reconnection.
- Timing check (corrected labels): every fault's physical onset within 0.1 s of NOW (session 1: up to 9.5 s late).
- Original detector (no MAD floor) z=5 on session 2 (corrected): precision 0.57, 250 FP samples in 4.5 min quiet.
- Per method (corrected): only spike recall 1.00 precision 1.00; only shift nothing; only jump recall 1.00,
  precision 1.00 (19 flags: every fault here has a > 5 C step); only flatline recall 0.50 (dropout_1,
  dropout_extra, stuck = the pulls that lasted >= 0.8 s).
- Scoring fix applied to all sessions: overlapping windows resolved as fault > recovery > quiet (before, quiet
  could override recovery; only affected real_session2_corrected). Onset search no longer looks past the
  previous fault. Session 1 numbers unchanged.
- Screenshot: ~/Desktop/partCss.png (clean dashboard view of session 2; the drop at ~02:24:45 is the aborted
  first attempt, before the session).
