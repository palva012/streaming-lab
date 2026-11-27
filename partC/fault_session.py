"""Guided real-fault session for Part C (run it yourself in a terminal).

usage: .venv/bin/python partC/fault_session.py [session_name]     (default: real_session2)

Session 1 (partC/real_session) used Enter presses to mark faults; the presses came a few
seconds after the actions. This version marks time itself: it counts down "3, 2, 1, NOW"
and records the NOW moment, and you act on NOW. Dropouts and the stuck sensor are made
by pulling the 3V3 jumper wire (at the ESP32 end), so fingers never warm the thermistor.

Writes partC/<session_name>/labels.csv  (event, kind, start_ms, end_ms)
kind = fault (must be detected), recovery (sensor settling after a fault: neither a
hit nor a false alarm), quiet (nothing touched: any flag is a false alarm).
"""
import csv, os, sys, time

NAME = sys.argv[1] if len(sys.argv) > 1 else "real_session2"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), NAME)
os.makedirs(OUT, exist_ok=True)
rows = []


def now_ms():
    return int(time.time() * 1000)


def countdown(secs, msg):
    print(f"\n{msg}")
    end = time.time() + secs
    while (left := end - time.time()) > 0:
        print(f"\r    {int(left) + 1:3d} s left ", end="", flush=True)
        time.sleep(min(1, left))
    print("\r    done.        ")


def go(action):
    """Announce an action, count 3-2-1, return the time of NOW."""
    print(f"\n>>> GET READY: {action}")
    for i in (3, 2, 1):
        print(f"    {i}...", flush=True); time.sleep(1)
    t = now_ms()
    print("    *** NOW ***", flush=True)
    return t


def timed(event, kind, secs, msg):
    s = now_ms(); countdown(secs, msg); rows.append((event, kind, s, now_ms()))


print(f"Real-fault session '{NAME}' (about 9 minutes).")
print("Before starting: find the jumper wire that goes from the ESP32's 3V3 pin to the thermistor.")
print("You will pull THAT wire out at the ESP32 end (not the thermistor) for dropouts and the stuck sensor.")
print("Act exactly when you see *** NOW ***. Hands off the thermistor otherwise.")
input("Press Enter to begin...")

timed("baseline", "quiet", 120, "STEP 1/5  Do NOT touch anything for 2 minutes (normal data).")

s = go("pinch the thermistor bead between two fingers and HOLD it")
countdown(30, "Keep holding...")
e = go("LET GO of the thermistor")
rows.append(("heat", "fault", s, e))
timed("heat_recovery", "recovery", 90, "Hands off: the sensor is cooling back down.")
timed("quiet_2", "quiet", 30, "Hands off.")

print("\nSTEP 3/5  DROPOUTS: 3 times, pull the 3V3 wire out and push it straight back in (about half a second)")
for i in range(1, 4):
    s = go(f"dropout {i}/3: pull the 3V3 wire out and push it straight back in")
    time.sleep(3)
    rows.append((f"dropout_{i}", "fault", s, now_ms()))
    timed(f"dropout_{i}_recovery", "recovery", 3, "Hands off.")
    timed(f"quiet_dropout_{i}", "quiet", 20, "Hands off.")

s = go("STUCK SENSOR: pull the 3V3 wire out and LEAVE it out")
countdown(25, "Leave it out...")
e = go("push the 3V3 wire back in firmly")
rows.append(("stuck", "fault", s, e))
timed("stuck_recovery", "recovery", 10, "Hands off.")

timed("final_quiet", "quiet", 60, "STEP 5/5  Do NOT touch anything for 1 minute.")
with open(os.path.join(OUT, "labels.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["event", "kind", "start_ms", "end_ms"]); w.writerows(rows)
print(f"\nAll done. Labels saved to {os.path.join(OUT, 'labels.csv')}")
for r in rows:
    print(f"  {r[0]:22s} {r[1]:9s} {(r[3] - r[2]) / 1000:6.1f} s")
