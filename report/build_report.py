"""Build the lab report (.docx) from our saved figures and numbers.

usage: .venv/bin/python report/build_report.py
writes report/Streaming_Telemetry_Lab_Report.docx

Every number in the text comes from the notes/results files of this repository:
partB/NOTES.md, partB/results_runs.csv, partC/NOTES.md, partC/results/, partC/real_session*/,
partD/NOTES.md, partD/results_runs.csv, partF/MEMO.md, partF/alert_stats*.csv.
"""
import os
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Inches, RGBColor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIG = lambda *p: os.path.join(ROOT, *p)
OUT = os.path.join(ROOT, "report", "Streaming_Telemetry_Lab_Report.docx")
FONT = "Times New Roman"

doc = Document()
sec = doc.sections[0]
sec.left_margin = sec.right_margin = Inches(1.0)
sec.top_margin = sec.bottom_margin = Inches(0.9)


def set_font(run_or_style, size=12, bold=None, italic=None):
    f = run_or_style.font
    f.name = FONT; f.size = Pt(size)
    if bold is not None: f.bold = bold
    if italic is not None: f.italic = italic
    el = run_or_style.element if hasattr(run_or_style, "element") else run_or_style._element
    rpr = el.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts"); rpr.append(rfonts)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(a), FONT)


normal = doc.styles["Normal"]
set_font(normal, 12)
normal.paragraph_format.space_before = Pt(0)
normal.paragraph_format.space_after = Pt(4)
normal.paragraph_format.line_spacing = 1.0
for name, size in (("Heading 1", 13), ("Heading 2", 12)):
    st = doc.styles[name]; set_font(st, size, bold=True, italic=False)
    st.font.color.rgb = RGBColor(0, 0, 0)
    st.paragraph_format.space_before = Pt(8 if name == "Heading 1" else 5)
    st.paragraph_format.space_after = Pt(3)
    st.paragraph_format.keep_with_next = True


def para(text="", align=None, size=12, bold_lead=None, italic=False, keep_next=False, space_after=None):
    """Paragraph with **bold** segments marked by double asterisks."""
    p = doc.add_paragraph()
    if align: p.alignment = align
    if keep_next: p.paragraph_format.keep_with_next = True
    if space_after is not None: p.paragraph_format.space_after = Pt(space_after)
    parts = text.split("**")
    for i, part in enumerate(parts):
        if part:
            r = p.add_run(part); set_font(r, size, bold=(i % 2 == 1), italic=italic)
    return p


def bullet(text, size=12):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2)
    for i, part in enumerate(text.split("**")):
        if part:
            r = p.add_run(part); set_font(r, size, bold=(i % 2 == 1))
    return p


def heading(text, level=1):
    h = doc.add_heading(level=level)
    r = h.add_run(text); set_font(r, 13 if level == 1 else 12, bold=True, italic=False)
    r.font.color.rgb = RGBColor(0, 0, 0)
    return h


def figure(path, width, caption):
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True; p.paragraph_format.space_after = Pt(1)
    p.add_run().add_picture(path, width=Inches(width))
    c = para(caption, align=WD_ALIGN_PARAGRAPH.CENTER, size=10, italic=True, space_after=6)
    return c


def table(caption, header, rows, widths, size=10):
    """Table that cannot split across pages: rows cantSplit + every paragraph keep_with_next."""
    para(caption, size=10, italic=True, keep_next=True, space_after=2)
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.style = "Table Grid"; t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    tblpr = t._tbl.tblPr                                   # fixed layout so the column widths are respected
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblpr.append(lay)
    grid = t._tbl.tblGrid
    for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(w * 1440)))
    for ci, w in enumerate(widths):
        t.columns[ci].width = Inches(w)
    for ri, row in enumerate([header] + rows):
        tr = t.rows[ri]._tr
        trpr = tr.get_or_add_trPr()
        cs = OxmlElement("w:cantSplit"); trpr.append(cs)
        if ri == 0:
            th = OxmlElement("w:tblHeader"); trpr.append(th)
        for ci, val in enumerate(row):
            cell = t.rows[ri].cells[ci]
            cell.width = Inches(widths[ci])
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.keep_with_next = ri < len(rows)
            r = p.add_run(str(val)); set_font(r, size, bold=(ri == 0))
    after = doc.add_paragraph(); after.paragraph_format.space_after = Pt(2)
    fmt = after.paragraph_format; fmt.line_spacing = Pt(4)
    return t


# ------------------------------------------------------------------ title page
tp = para("A Streaming Telemetry Pipeline with Anomaly Detection", align=WD_ALIGN_PARAGRAPH.CENTER, size=20, space_after=30)
tp.paragraph_format.space_before = Pt(170)
for line in ("Pranav Arthur Alvares", "Course: EECE 3130", "To: Dr. Hossein Asghari", "Loyola Marymount University",
             "November 27, 2026"):
    para(line, align=WD_ALIGN_PARAGRAPH.CENTER, size=14, space_after=6)
para("Code, configuration, data and plots: https://github.com/palva012/streaming-lab", align=WD_ALIGN_PARAGRAPH.CENTER,
     size=12, space_after=0)

# ------------------------------------------------------------------ A
heading("1. Pipeline (Part A)").paragraph_format.page_break_before = True
para("Everything runs in Docker on one laptop (HP, AMD A8-7410, 4 cores, 10 GB RAM, Linux Mint). Data flows "
     "**device → MQTT (Mosquitto) → Telegraf → InfluxDB 2.7 → Grafana** (Figure 1). Devices publish JSON "
     "{device, t_ms, seq, value} to lab/stream/<device>/telemetry. Telegraf has three MQTT inputs: raw telemetry, the "
     "detector's scored messages, and Mosquitto's $SYS counters; it also records its own statistics (buffer size, "
     "drops, write time). It writes batches of up to 1,000 points every second and can hold 10,000 points if InfluxDB "
     "is slow. detect.py is a second MQTT consumer: it scores each sample and republishes it with an anomaly flag. "
     "The real device is an ESP32 with a 10 kΩ thermistor (10 kΩ divider on GPIO34), sampling 10 times a second with "
     "NTP time. loadgen.py simulates many devices; each message carries a per-device sequence number so every lost "
     "message can be counted.")
figure(FIG("report", "figures", "architecture.png"), 6.3, "Figure 1. Pipeline architecture (docker-compose.yml, telegraf.conf, mosquitto.conf in the repository).")
para("The Grafana dashboard has a value-per-device panel, a message-rate panel (messages that actually landed in "
     "InfluxDB in the last 10 s) and, from Part C, red anomaly markers, a per-device anomaly counter and an alert rule. "
     "Checkpoint: three simulated devices at 5 Hz showed three moving lines and a rate of 15.0 msg/s (Figure 2); a "
     "15-minute run delivered 13,500 of 13,500 messages.")
figure(FIG("report", "figures", "partA_dashboard.png"), 6.3, "Figure 2. Dashboard with three simulated devices (load-0/1/2) and the live message rate.")

# ------------------------------------------------------------------ B
heading("2. Throughput, latency and loss (Part B)")
para("**Method.** 10 simulated devices, QoS 0, 60 s per run, 3 repeats per rate, rates run in mixed order. The generator "
     "uses the laptop's clock, the same clock as the containers, so there is no clock skew. Alone it reached 9,995 "
     "msg/s, and in every run it sent within 0.1 % of the target. After each run I counted stored messages per device "
     "and missing sequence numbers, and read the counters of every stage: generator publish errors, Mosquitto $SYS "
     "(received, dropped), Telegraf (messages taken in, dropped, buffer size, write time) and InfluxDB write errors. "
     "Latency has two parts: **device→Telegraf** (Telegraf stamps each point when it receives it) and **end-to-end**, "
     "from a probe that polls InfluxDB about every 0.13 s and records when each message of one device first becomes "
     "visible (accurate to about ±0.15 s).")
table("Table 1. Throughput, loss and latency (3 runs per rate; ranges are min-max over the runs).",
      ["Offered (msg/s)", "Received / sent, per run", "Device→Telegraf median", "End-to-end median", "End-to-end max"],
      [["100", "1.000, 1.000, 1.000", "3.5-3.7 ms", "529-553 ms", "1.08 s"],
       ["500", "1.000, 1.000, 1.000", "2.9-3.1 ms", "548-553 ms", "1.09 s"],
       ["2,000", "1.000, 1.000, 1.000", "2.9-3.4 ms", "310-325 ms", "1.06 s"],
       ["3,000", "1.000, 0.950, 1.000", "2.8 ms-7.5 s", "0.23-7.6 s", "13.4 s"],
       ["4,000", "0.620, 0.722, 0.730", "5.2-13.0 s", "5.5-13.1 s", "18.8 s"],
       ["5,000", "1.000, 1.000, 1.000", "84-222 ms", "238-396 ms", "1.09 s"],
       ["6,000", "0.924, 0.924, 0.961", "4.6-6.1 s", "4.7-6.2 s", "9.8 s"],
       ["10,000", "0.454, 0.541, 0.569", "6.6-20.4 s", "6.8-20.5 s", "32.7 s"]],
      [0.9, 1.6, 1.35, 1.25, 1.0])
para("**Ceiling.** 2,000 msg/s is the highest rate with no loss in every run; above it, whether a run loses data "
     "depends on how fast Telegraf manages to read (below). **Latency.** Without overload, a message reaches Telegraf "
     "in about 3 ms but becomes visible in InfluxDB only after about 0.55 s at 100-500 msg/s, because Telegraf writes "
     "once per second. At 2,000-3,000 msg/s it is faster (about 0.23-0.31 s) because a 1,000-point batch fills before "
     "the 1 s timer. Under overload latency climbs before loss starts: in one 4,000 msg/s run the median latency rose "
     "from 0.3 s to about 16 s over 20 s, and the broker's first drop came at 22.9 s.")
para("**Where the loss happens.** In every run the generator had no publish errors, the broker received every "
     "message, Telegraf dropped nothing, InfluxDB returned no write errors, and everything Telegraf took in was "
     "stored. The loss is between Mosquitto and Telegraf: Telegraf read too slowly, Mosquitto's queue for it filled, "
     "and Mosquitto threw messages away (QoS 0). In every lossy run without a disconnect, the missing count equals the "
     "broker's drop counter exactly (e.g. 66,623 missing and 66,623 dropped). In 3 runs Telegraf also hit its MQTT "
     "keep-alive timeout (the broker's reply was stuck behind the backlog), and the messages still in transit were "
     "lost without being counted.")
figure(FIG("partB", "plots", "b6_telegraf_modes.png"), 6.2, "Figure 3. Telegraf's intake in every run (left) and against the time of each InfluxDB write (right).")
para("Telegraf showed **two operating modes** (Figure 3). In the good mode it kept up to about 5,000 msg/s with "
     "writes taking 24-63 ms; in the slow mode it took in only 2,260-2,370 msg/s from the first seconds of a run, "
     "with writes taking 99-110 ms. All three 4,000 msg/s runs fell into the slow mode and all three 5,000 msg/s runs "
     "into the good mode, which is why 4,000 lost data and 5,000 did not. Telegraf stops reading MQTT while 1,000 "
     "messages wait to be written (max_undelivered_messages), so slower writes mean slower reading. I did not find what "
     "puts a run into the slow mode; no container used a full CPU core.")

# ------------------------------------------------------------------ C
heading("3. Streaming anomaly detection (Part C)")
para("**Changes to detect.py.** Live mode now keeps one detector per device (the original mixed all devices into "
     "one window); each method can be switched off (--no-spike, --no-shift, --no-jump, --no-flat); and a new "
     "--mad-floor option sets a minimum for the noise scale (below). The changed detector reproduces the original "
     "results exactly.")
table("Table 2. Threshold sweep on the synthetic signal (4 injected faults; event-level scoring).",
      ["z", "3", "4", "5", "6", "8", "10", "12", "15", "20"],
      [["Precision (handout signal)", "0.57", "0.80", "0.95", "1.00", "1.00", "1.00", "1.00", "1.00", "1.00"],
       ["Recall (handout signal)", "1.00", "1.00", "1.00", "1.00", "1.00", "1.00", "0.75", "0.75", "0.75"],
       ["Precision (mean of 10 seeds)", "0.56", "0.73", "0.82", "0.93", "1.00", "1.00", "1.00", "1.00", "1.00"],
       ["Recall (mean of 10 seeds)", "1.00", "1.00", "1.00", "1.00", "1.00", "1.00", "0.95", "0.83", "0.75"]],
      [2.05] + [0.49] * 9)
figure(FIG("partC", "plots", "c1_precision_recall_vs_z.png"), 4.6, "Figure 4. Precision and recall against the threshold z.")
para("**Trade-off.** Raising z removes false alarms first (precision 0.57 → 1.00 between z = 3 and z = 5.5) while "
     "recall stays 1.00; only above z = 10 are real faults missed, the level shift first. For monitoring, where "
     "false alarms tire operators, a high z is right; for safety, where a missed fault is worse, a lower z is "
     "right (memo, Section 5).")
para("**What each method catches** (z = 5): the robust z-score alone catches the spike burst, the level shift and the "
     "jump (recall 0.75); the rate-of-change gate catches the spike burst and the jump; the flatline gate catches only "
     "the flatline; the EWMA method flags nothing at z = 5. All false positives come from the robust z-score: at z = 4, "
     "removing it leaves 0 false positives and recall 1.00. **The flatline fault is invisible to the z-score and EWMA "
     "methods:** during the stuck period the largest |z| was 1.17 and the largest |EWMA z| 0.90, against a threshold "
     "of 5, because a stuck sensor has no variance to trigger on. Without the flatline gate, recall drops to 0.75 and "
     "a whole fault class is missed silently.")
para("**Real sensor noise.** On the ESP32 the original detector raised 555 false flags in 8.6 quiet minutes at z = 5. "
     "The ADC sits on almost the same value for many samples (MAD about 0.03 °C) and then dips 0.15-0.8 °C, so harmless "
     "dips get z-scores of 10-30. From this quiet data only, before any fault test, I set a floor on the MAD of 0.13 °C "
     "(0.6745 × the 0.19 °C noise standard deviation). At z = 5 this left 0 false flags in the same 8.6 minutes, and "
     "these settings (z = 5, floor 0.13 °C) were locked before the fault sessions.")
table("Table 3. Real faults on the ESP32 (detector settings locked before both sessions: z = 5, MAD floor 0.13 °C).",
      ["Session", "Faults caught", "Precision", "False flags in untouched time"],
      [["1: Enter-press labels, strict", "5/5", "0.72", "1 in 4.5 min"],
       ["1: labels moved to the measured physical onset", "5/5", "0.88", "1 in 4.5 min"],
       ["2: countdown labels, as recorded", "5/5", "0.82", "extra pull counted as false"],
       ["2: plus the extra pull I reported", "6/6", "1.00", "0 in 4.4 min"],
       ["Same data, original detector (no floor), session 2", "6/6", "0.57", "250 in 4.4 min"]],
      [3.0, 1.0, 0.9, 1.6])
para("Faults were a 30 s pinch (heat, level shift), three half-second dropouts and a 27-31 s unplug (stuck sensor). "
     "In session 1 I lifted a thermistor leg and pressed Enter after acting, so labels came up to 10 s late (3.3 s for "
     "the heat, 9.5 s for the first dropout); the raw temperature shows the true start (first reading below 0 °C, or "
     "1 °C above the baseline). Session 2 used a countdown and pulled the 3V3 wire instead of touching the sensor; every "
     "fault started within 0.1 s of its label. I accidentally pulled the "
     "wire once more than planned; I report both scorings. The only flags outside faults in session 2 came in the 2-3 s "
     "after reconnection, while the detector's 6 s window still held the unplugged readings. An unplugged thermistor "
     "reads an impossible -31.6 °C, so the z-score and the jump gate also catch a real unplug; the flatline gate is what "
     "protects against a sensor that freezes at a believable value.")
figure(FIG("report", "figures", "partC_session1_dashboard.png"), 6.0,
       "Figure 5. Session 1 on the dashboard (02:00:48-02:09:13): heat at 02:03, dropouts at about 02:05:35-02:07:00, stuck sensor at 02:07:30. Red dots are samples flagged by detect.py.")
figure(FIG("report", "figures", "partC_session2_dashboard.png"), 6.0,
       "Figure 6. Session 2 (02:25:00-02:32:44; the dip at 02:24:30 is an aborted first attempt): heat at 02:27, dropouts at 02:29:40-02:30:40, stuck sensor at 02:31.")
para("The Grafana alert fires when any sample was flagged in the last 30 s (checked every 10 s). In session 1 it went "
     "to Alerting at 02:03:00, 7 s after the heat started, and again from 02:05:40 to 02:08:40 during the dropouts and "
     "the stuck sensor.")

# ------------------------------------------------------------------ D
heading("4. Backpressure and the buffering trade-off (Part D)")
para("InfluxDB was limited to 0.2 CPU core (docker update --cpus 0.2). I added two queue measurements, read about once "
     "a second: bytes waiting in Mosquitto's network send queue toward Telegraf, and bytes waiting in Telegraf's receive "
     "queue. In 40 s ramps nothing was lost up to 4,000 msg/s, but device→Telegraf latency grew from 3 ms (500 msg/s) to "
     "a 6.5 s median and 16 s maximum (4,000 msg/s): the buffers were filling.")
figure(FIG("partD", "plots", "d1_propagation_sustained4000.png"), 4.6,
       "Figure 7. Sustained overload, 4,000 msg/s for 120 s, InfluxDB at 0.2 CPU: queues, Telegraf buffer, latency and loss.")
para("**Propagation** (Figure 7, 4,000 msg/s for 120 s). First Telegraf's receive queue filled (to about 4.8 MB) while "
     "latency rose from 1.6 s to 14 s; then Mosquitto's send queue filled (to about 3.5 MB) while latency reached 27 s; "
     "nothing was lost for the first ~68 s. Then Mosquitto started dropping (87,288 counted), and at ~103 s Telegraf's "
     "keep-alive timed out and the ~8 MB in transit was discarded. Only 0.659 of the messages were stored. Telegraf "
     "itself dropped nothing and its buffer never passed 1,032: it stops reading at 1,000 waiting messages, so the queue "
     "backs up into the broker and **the broker sheds the load**.")
table("Table 4. The two cures, InfluxDB at 0.2 CPU (big buffer = metric_buffer_limit and max_undelivered_messages 100,000).",
      ["Load", "Telegraf setting", "Delivered", "Telegraf buffer max", "End-to-end max"],
      [["4,000/s, 70 s burst", "default", "0.897", "1,013", "14.5 s"],
       ["4,000/s, 120 s", "buffer limit 100,000 only", "0.718", "1,019", "16.9 s"],
       ["4,000/s, 70 s / 120 s / 300 s", "big buffer", "1.000 each", "21,094 / 51,939 / 91,940", "5.0-5.1 s"],
       ["6,000/s, 30 s burst", "default", "0.619", "1,013", "9.7 s"],
       ["6,000/s, 30 s burst", "big buffer", "1.000", "70,177", "6.7 s"],
       ["6,000/s, 180 s", "big buffer", "0.660", "100,000 (full)", "5.2 s"],
       ["4,000 samples/s, 120 s, 1 s mean at the edge", "default", "1.000 (1,200 msgs)", "2", "0.9 s"]],
      [2.0, 1.55, 1.05, 1.35, 0.95])
para("**Bigger buffer.** Raising metric_buffer_limit alone changed nothing (the buffer still peaked at about 1,000). "
     "Only when Telegraf was also allowed to read ahead did the buffer work: it absorbed every burst, and it also raised "
     "the throughput into the slow database from 2,723-3,156 to 3,553-4,053 metrics/s, because Telegraf no longer waits "
     "between batches. At 6,000 msg/s sustained the buffer filled to its 100,000 limit after about 60 s, Telegraf "
     "stopped reading, and the broker dropped 240,810 messages (plus two Telegraf disconnects): only 0.660 was stored. "
     "**A buffer delays loss; it cannot prevent it when the average input rate exceeds what the sink can take.**")
para("**Shedding at the edge.** With the same 10 devices still sampling 4,000 times per second but each publishing one "
     "1 s mean (with count, min and max), the pipeline carried 10 msg/s: every message stored, every device-second "
     "covered, and InfluxDB used 8.9 % CPU. The information lost is known in advance (the detail inside each second). "
     "Random loss is different: in the lossy runs only 72-98 % of device-seconds had any data and gaps lasted up "
     "to 27 s, long enough to hide a fault. A rarely-reporting, deep-sleeping node is the extreme of edge shedding; a "
     "high-rate vibration sensor, whose detail matters, is the case that needs a durable buffer.")

# ------------------------------------------------------------------ F memo
heading("5. Design memo: S3, anomaly-driven alerting (Part F)").paragraph_format.page_break_before = True
para("**Question.** Operators ignore noisy alerts. Which operating point should we ship, and what false-alarm rate can we defend?")
para("**Recommendation.** Robust z-score at **z = 8 with the 0.13 °C MAD floor** measured from the sensor's own quiet "
     "data; keep the flatline and jump gates; page when any sample is flagged within 30 s. For a safety use, where a "
     "missed fault is worse than a false page, use z = 5 with the same floor.")
bullet("**The floor matters more than the threshold.** Over 17.5 minutes of untouched real data (calibration plus the "
       "quiet parts of both sessions), without the floor the alert would have been wrongly on for 87-96 % of the time at "
       "every z from 3 to 10. With the floor: 8 false flags at z = 4, 1 at z = 5 (alert on 1.4 % of the time), none at z = 6-10.")
bullet("**Why z = 8.** Synthetic (10 seeds): precision 0.82 at z = 5, 0.93 at z = 6 and 1.00 at z = 8, recall 1.00 up "
       "to z = 10. Real: all 11 faults caught at z = 5-8; z = 10 missed a short dropout. z = 8 is the lowest threshold "
       "with no false positives on either data set and stays two units below where misses begin. In session 2 it "
       "flagged faults with a median delay of 0.1 s and at most 1.2 s.")
bullet("**The false-alarm rate we would ship, stated honestly.** We saw 0 false alerts in 17.5 minutes. Zero events in "
       "17.5 minutes only shows the rate is below about 10 per hour (95 % upper bound, rule of three: 3/17.5 min). "
       "Claiming fewer than one false page per day needs at least three quiet days, so a multi-day soak test per "
       "sensor comes before production, with the floor measured per sensor.")
bullet("**Keep the dedicated gates.** A sensor frozen at a believable value is invisible to the z-score and EWMA; a real "
       "unplug reads an impossible -31.6 °C, which the jump gate alone caught in all 6 session-2 faults with no false "
       "flags. The EWMA method never fired at z ≥ 5 and needs its own threshold or can be dropped.")
para("**Risk.** One sensor, one room and about 27 minutes of real data; every new sensor needs its own noise floor.")

# ------------------------------------------------------------------ Limitations
heading("6. Limitations")
bullet("**Part E (Kafka) was not done.** It is optional, and Kafka plus ZooKeeper/KRaft is heavy for a 4-core, 10 GB "
       "laptop that already runs the pipeline and the load generator. Part D shows the problem a durable log would fix: "
       "loss happened at the broker because QoS 0 messages have nowhere to wait.")
bullet("**Single host.** The generator, broker, Telegraf and InfluxDB share 4 cores, so the ceilings describe this laptop "
       "and this configuration, not each component alone. The load is synthetic.")
bullet("**Latency.** The generator uses the host clock, so there is no skew; the ESP32 uses NTP. End-to-end latency comes "
       "from a polling probe on one device (±0.15 s in Part B, 0.5 s polling in Part D) that also adds load to InfluxDB.")
bullet("**Open question.** What triggers Telegraf's slow mode in Part B is not identified.")
bullet("**Production** would add replication, TLS and authentication on MQTT and InfluxDB, QoS 1 or a durable log for data "
       "that must not be lost, high availability, and long soak tests of the alert rate.")

doc.save(OUT)
print("saved", OUT)
