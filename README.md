# OBD-II AI Diagnostics — SIL (software-in-the-loop)

Python pipeline for the capstone **AI-Based Smart Automobile Analysis Using On-Board Diagnostics**
(Dept. of ECE, Sathyabama Institute of Science and Technology, Chennai).
It scores recorded and synthetically augmented OBD-II drives with a **frozen K-Means + TEDA model**
and pushes the results to **InfluxDB → Grafana**.

Companion repo (hardware side: STM32F407 + MCP2551 + ESP32): **Smart-OBD-II-HIL**.

> This pipeline is **Python-only**. No STM32, FreeRTOS or MQTT is involved here — the live-replay script
> replays *pre-computed* results into InfluxDB; it is not live OBD acquisition.

## Authors
- **Pradhyumna D Rao** — data preparation, InfluxDB/Grafana pipeline, project documentation
- **Siva Subramanian B** ([@SivaSubramanianB](https://github.com/SivaSubramanianB)) — K-Means + TEDA model and evaluation (`models/`, `src/evaluate_augmented_v1.py`, `results/`)

## Pipeline

```
recorded OBD-II log (MF4) --data_prep/--> CSV --> augmented scenarios A0..A6
   --> 30 s windows, 5 s step, >=24 samples/window
   --> frozen K-Means (k=3, 15 features) + TEDA (9 features, squared-Mahalanobis threshold 9.0)
   --> results/*.csv --> InfluxDB (measurement obd_simulation_window) --> Grafana
```

Dataset columns: `rpm, speed, throttle, engine_load, coolant_temp` (1 Hz). K-Means uses 15 window features and TEDA uses 9 (see `results/*/run_metadata.json`).
Scenarios: `A0_original_reference`, `A1_rpm_variability`, `A2_acceleration_pulse`, `A3_sustained_demand`,
`A4_lugging_like`, `A5_abrupt_transition`, `A6_cluster0_synthetic` (180 s each, 31 windows each = 217 windows for A0–A6).

## Repository layout

| Path | What |
|---|---|
| `data_prep/` | `mf4read.py` (CAN-ID census of an MF4 log), `prepare_vehicle_data.py` (merge exported PID CSVs), `vehicle_dataset_influx.py` (upload to InfluxDB) |
| `src/evaluate_augmented_v1.py` | validate dataset, window it, score with the frozen model, write `results/` |
| `src/import_simulation_to_influx.py` | one-shot import of result windows into InfluxDB |
| `src/replay_simulation_live.py` | replay result windows into InfluxDB as live-arriving points |
| `data/` | **not committed** — see Data & attribution; place `vehicle_dataset_augmented_v1_1.csv` here |
| `models/frozen_kmeans_teda9_model.joblib` | frozen model (not retrained during evaluation) |
| `results/v1_A0-A5_test1/`, `results/v1_1_A0-A6/` | evaluation outputs per dataset version |
| `dashboard/influx/checks.flux` | Flux integrity checks (31 windows per scenario, 217 total) |
| `dashboard/grafana/` | exported Grafana dashboard JSON |
| `scripts/start_dashboard.bat` | Windows: start InfluxDB, Grafana (NSSM service), image renderer |
| `scripts/run_replay.bat` | Windows: live replay of the A0–A6 results |

## Quick start (Windows)

```bat
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

:: 1) evaluate (writes results\v1_1_A0-A6\)
python src\evaluate_augmented_v1.py

:: 2) configure InfluxDB access (never commit influx.env)
copy influx.env.example influx.env     &:: then edit it

:: 3) import once, or replay continuously
python src\import_simulation_to_influx.py
scripts\run_replay.bat
```

`scripts\start_dashboard.bat` and `data_prep\vehicle_dataset_influx.py` read secrets from the environment (`GRAFANA_RENDER_TOKEN`, `INFLUX_TOKEN`). `scripts\start_dashboard.bat` expects `GRAFANA_RENDER_TOKEN` in your environment (image-renderer auth token).
Grafana: <http://localhost:3000> · InfluxDB: <http://localhost:8086>.

## Grafana dashboard
Import `dashboard/grafana/*.json` (Dashboards → New → Import) and point the data source at your InfluxDB
(Flux, bucket `simulation_test`). Run `dashboard/influx/checks.flux` in the InfluxDB Data Explorer to verify counts.

## Data & attribution
Recorded OBD-II data comes from the **OBD2 data pack (obd2-pack-v5) by CSS Electronics** — <https://www.csselectronics.com> —
used with the vendor's permission for this academic project. At the vendor's request the original recordings and the
datasets derived from them are **not redistributed** in this repository; only decoded/derived results (`results/`) are.
Obtain the data pack from CSS Electronics to reproduce the pipeline.

## Notes
- Fault injection uses abrupt step changes; gradual ramps are absorbed by TEDA's adaptive baseline.
- Secrets live only in `influx.env` (git-ignored). See `influx.env.example`.
