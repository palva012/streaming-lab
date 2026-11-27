# A Streaming Telemetry Pipeline with Anomaly Detection

EECE 3130 lab (Dr. Hossein Asghari), Pranav Arthur Alvares.

ESP32 or a load generator → MQTT (Mosquitto) → Telegraf → InfluxDB 2.7 → Grafana, with `detect.py` as a second MQTT
consumer that writes anomaly flags back. Everything runs in Docker on one laptop (AMD A8-7410, 4 cores, 10 GB RAM,
Linux Mint). Part E (Kafka) was not done; see the report's Limitations.

The report is `report/Streaming_Telemetry_Lab_Report.docx` (PDF next to it). Every number in it comes from the data
and notes in this repository: `partB/NOTES.md`, `partC/NOTES.md`, `partD/NOTES.md`, `partF/MEMO.md`.

## Layout
| Path | What it is |
|---|---|
| `docker-compose.yml`, `mosquitto.conf`, `telegraf.conf` | the pipeline (Part A) |
| `grafana/provisioning/` | InfluxDB data source (loaded automatically) |
| `grafana/dashboards/pipeline.json` | dashboard export (value per device + anomaly dots, message rate, anomaly counter) |
| `grafana/alerting/anomaly_rule.json` | alert rule: fires when any sample was flagged in the last 30 s |
| `esp32/esp32_publisher/` | ESP32 firmware (thermistor on GPIO34, 10 Hz, NTP time, PubSubClient) |
| `loadgen.py` | load generator: per-device `seq`, host clock, `--procs`, `--agg` (edge 1 s mean) |
| `detect.py` | detector: one detector per device, `--no-spike/--no-shift/--no-jump/--no-flat`, `--mad-floor` |
| `partC/detect_original.py` | the provided detector, unchanged, for comparison |
| `partB/` | throughput/latency/loss runner (`run_b.py`), sweeps, analysis, data, plots |
| `partC/` | offline evaluation, real-fault sessions (labels + telemetry), scoring, plots |
| `partD/` | backpressure runs (Telegraf config variants in `partD/configs/`), analysis, data, plots |
| `partF/` | S3 memo and the alert statistics it uses |
| `report/` | report builder, figures, the .docx report |

## Reproduce
Requirements: Docker with compose, Python 3.12, `mosquitto-clients`.

```bash
docker compose up -d                       # Mosquitto :1883, InfluxDB :8086 (lab / lablablab), Grafana :3000 (admin / admin)
python3 -m venv .venv && .venv/bin/pip install paho-mqtt numpy pandas matplotlib influxdb-client python-docx
# dashboard and alert (Grafana API)
curl -u admin:admin -H 'Content-Type: application/json' -XPOST localhost:3000/api/dashboards/db -d @grafana/dashboards/pipeline.json
curl -u admin:admin -H 'Content-Type: application/json' -XPOST localhost:3000/api/folders -d '{"uid":"lab-alerts","title":"Streaming Lab Alerts"}'
curl -u admin:admin -H 'Content-Type: application/json' -H 'X-Disable-Provenance: true' -XPOST localhost:3000/api/v1/provisioning/alert-rules -d @grafana/alerting/anomaly_rule.json
```
The data source UID in the dashboard JSON (`P951FEA4DE68E13C5`) is the one Grafana gave the provisioned data source here;
if yours differs, replace it in `pipeline.json`.

| Part | Command(s) |
|---|---|
| A | `.venv/bin/python loadgen.py localhost 3 5 120` and watch the dashboard |
| B | `bash partB/run_all.sh` and `bash partB/run_ceiling.sh`, then `.venv/bin/python partB/analyze_b.py` |
| C, offline | `.venv/bin/python detect.py replay --z 5`, then `.venv/bin/python partC/evaluate_c.py` |
| C, live | `.venv/bin/python -u detect.py live --broker localhost --z 5 --mad-floor 0.13`; faults with `partC/fault_session.py`; score with `.venv/bin/python partC/score_real.py real_session2_corrected` |
| D | `docker update --cpus 0.2 influxdb`, then `bash partD/run_d.sh`, `partD/run_d7.sh`, `partD/run_d8.sh`, then `.venv/bin/python partD/analyze_d.py`. Remove the limit afterwards by recreating the container: `docker compose up -d --force-recreate --no-deps influxdb` (`docker update --cpus 0` did not clear it). |
| F | `.venv/bin/python partF/alert_stats.py` |
| Report | `.venv/bin/python report/build_report.py` |

The ESP32 firmware needs `esp32/esp32_publisher/secrets.h` (WiFi name, password, laptop IP); copy
`esp32/secrets.h.example` there and fill it in. That file is git-ignored. If the Docker socket gives "permission denied"
in a shell started before you joined the `docker` group, run the commands through `sg docker -c "..."`.
