# Design memo, Scenario S3: anomaly-driven alerting

**To:** Dr. Hossein Asghari  **From:** Pranav Arthur Alvares  **Course:** EECE 3130
**Question:** Operators ignore noisy alerts. Which detector operating point should we ship, and what false-alarm rate can we defend?

## Recommendation
Ship the robust z-score at **z = 8 with a noise floor on the MAD of 0.13 °C** (measured from the sensor's own quiet
data), keep the **flatline and jump gates on**, and page when any sample is flagged in a 30 s window (the Grafana
rule we built). Measured result: every real fault caught (11 of 11), **zero false alerts in 17.5 minutes of untouched
real data**, and zero false positives on 10 synthetic test signals. For a safety use, where a missed fault is worse
than a false page, use z = 5 with the same floor.

## Evidence (all from our runs; partC and partF/alert_stats.csv)
1. **The noise floor matters more than the threshold.** The ESP32 ADC sits on almost the same value for many samples,
   then dips briefly. The median absolute deviation (MAD) is only ~0.03 °C, so harmless dips get huge z-scores.
   Without the floor the alert would have been wrongly on for 87-96 % of untouched time at every z from 3 to 10
   (555 false flags in the first 8.6 quiet minutes at z = 5). With the floor at 0.13 °C (0.6745 x the 0.19 °C noise
   standard deviation, set before any fault test): 1 false flag at z = 5 and none at z = 6 to 10.
2. **The threshold curve.** Synthetic signal, mean of 10 seeds: precision 0.56 at z = 3, 0.82 at z = 5, 0.93 at z = 6
   and 1.00 at z = 8 and 10, with recall 1.00 up to z = 10. Misses start at z = 12 (the level shift: mean recall 0.95)
   and recall falls to 0.75 from z = 20. On the real ESP32 sessions, z = 5 to 8 caught all 11 faults; z = 10 missed one
   short dropout in session 1.
3. **Why z = 8.** It is the lowest threshold with no false positives on either data set, and it keeps a margin of
   two z-units below the point where real faults begin to be missed (z = 10). In session 2, where the fault labels
   match the physical onset within 0.1 s, z = 8 flagged faults with a median delay of 0.1 s and at most 1.2 s.
4. **The false-alarm rate we would ship, stated honestly.** We observed 0 false alerts in 17.5 minutes of
   untouched data. Zero events in 17.5 minutes only shows the rate is below about 10 per hour (95 % upper bound,
   rule of three: 3 / 17.5 min). We cannot yet promise "fewer than one false page per day"; that needs at least
   three days of quiet data. Before production, run a multi-day soak test per sensor and tune the floor per sensor.
5. **Keep the dedicated gates.** A sensor stuck at a plausible value is invisible to the z-score and the EWMA (max |z|
   1.17 and max |EWMA z| 0.90 during the synthetic flatline), so the flatline gate stays on. A real unplug reads
   -31.6 °C, an impossible value: in session 2 the jump gate alone caught all 6 faults with no false flags. The EWMA
   method never fired at z >= 5 on either data set; it needs its own threshold or can be removed.

## Risks
One sensor, one room, about 27 minutes of real data in total. Other sensors have different noise, so each needs its
own floor measured from its own quiet data.
