"""
Import the Augmented V1 frozen K-Means + TEDA evaluation into InfluxDB 2.x.

Expected result files (next to this script, inside one of the output folders):
  augmented_v1_results_testtest/
      window_features_and_scores.csv
      scenario_summary.csv
      validation_report.csv

or:
  augmented_v1_results/
      window_features_and_scores.csv
      scenario_summary.csv
      validation_report.csv

Configure these PowerShell environment variables before running:
  $env:INFLUX_URL = "http://localhost:8086"
  $env:INFLUX_ORG = "YOUR_ORG"
  $env:INFLUX_BUCKET = "YOUR_BUCKET"
  $env:INFLUX_TOKEN = "YOUR_WRITE_TOKEN"

Run:
  python import_simulation_to_influx.py
"""

import os
from pathlib import Path
from datetime import datetime, timezone, timedelta

import pandas as pd
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS


ROOT = Path(__file__).resolve().parent.parent   # repo root (this file lives in src/)
RESULT_DIR_CANDIDATES = [
    ROOT / "results" / "v1_1_A0-A6",
    ROOT / "results" / "v1_A0-A5_test1",
]
RESULT_DIR = next(
    (folder for folder in RESULT_DIR_CANDIDATES
     if (folder / "window_features_and_scores.csv").exists()),
    None
)

# All scenarios share the same simulation-time axis. This makes their curves
# line up in Grafana: t=15 s means the 15-second window centre in every scenario.
# Midnight UTC today is stable for repeat imports on the same day; identical
# points (same measurement/tags/timestamp) are updated rather than duplicated.
BASE_TIME_UTC = datetime.now(timezone.utc).replace(
    hour=0, minute=0, second=0, microsecond=0
)
from dotenv import load_dotenv

load_dotenv(ROOT / "influx.env")
URL = os.getenv("INFLUX_URL", "http://localhost:8086")
ORG = os.getenv("INFLUX_ORG")
BUCKET = os.getenv("INFLUX_BUCKET")
TOKEN = os.getenv("INFLUX_TOKEN")


def require_config():
    missing = [
        name for name, value in [
            ("INFLUX_ORG", ORG),
            ("INFLUX_BUCKET", BUCKET),
            ("INFLUX_TOKEN", TOKEN),
        ] if not value
    ]
    if missing:
        raise RuntimeError(
            "Missing environment variable(s): "
            + ", ".join(missing)
            + ". Set them in the VS Code PowerShell terminal first."
        )
    if RESULT_DIR is None:
        raise FileNotFoundError(
            "Could not find window_features_and_scores.csv in "
            "'results/v1_1_A0-A6' or 'results/v1_A0-A5_test1'."
        )


def add_numeric_fields(point, row, excluded_columns):
    """Add numeric CSV columns as Influx fields; booleans become 0/1."""
    for column, value in row.items():
        if column in excluded_columns or pd.isna(value):
            continue

        if isinstance(value, (bool,)):
            point = point.field(column, int(value))
        elif column in ("cluster_new", "sample_count", "windows", "rows"):
            point = point.field(column, int(value))
        elif isinstance(value, (int, float)) or hasattr(value, "item"):
            point = point.field(column, float(value))
    return point


def make_points(df, measurement, tag_columns, time_column=None, fixed_offset_s=0):
    points = []
    for _, row in df.iterrows():
        point = Point(measurement)

        for tag in tag_columns:
            point = point.tag(tag, str(row[tag]))

        excluded = set(tag_columns)
        point = add_numeric_fields(point, row, excluded)

        if time_column:
            offset = float(row[time_column])
        else:
            offset = fixed_offset_s

        point_time = BASE_TIME_UTC + timedelta(seconds=offset)
        point = point.time(point_time, WritePrecision.S)
        points.append(point)

    return points


def main():
    require_config()

    windows_path = RESULT_DIR / "window_features_and_scores.csv"
    summary_path = RESULT_DIR / "scenario_summary.csv"
    validation_path = RESULT_DIR / "validation_report.csv"

    for path in (windows_path, summary_path, validation_path):
        if not path.exists():
            raise FileNotFoundError(f"Required result file not found: {path}")

    windows = pd.read_csv(windows_path)
    summary = pd.read_csv(summary_path)
    validation = pd.read_csv(validation_path)

    required_window_columns = {
        "scenario_id", "scenario_type", "window_center_s",
        "rpm_mean", "speed_mean", "throttle_mean", "engine_load_mean",
        "cluster_new", "global_teda_score", "state_teda_score",
    }
    missing = required_window_columns - set(windows.columns)
    if missing:
        raise ValueError(f"Window CSV is missing required columns: {sorted(missing)}")

    # Convert anomaly flags to numeric 0/1 so Grafana can plot them easily.
    for flag in ("global_anomaly", "state_anomaly"):
        if flag in windows.columns:
            windows[flag] = windows[flag].astype(int)

    # The same elapsed time is used for each scenario; scenario_id is a tag,
    # so all scenario traces can be compared on one common x-axis.
    window_points = make_points(
        windows,
        measurement="obd_simulation_window",
        tag_columns=["scenario_id", "scenario_type"],
        time_column="window_center_s",
    )

    # Summary and validation rows are scenario-level records. Give them
    # fixed, nearby timestamps so they are visible in the same Grafana range.
    summary_points = make_points(
        summary,
        measurement="obd_simulation_scenario_summary",
        tag_columns=["scenario_id", "scenario_type"],
        fixed_offset_s=180,
    )

    validation_points = make_points(
        validation,
        measurement="obd_simulation_validation",
        tag_columns=["scenario_id"],
        fixed_offset_s=181,
    )

    all_points = window_points + summary_points + validation_points

    print(f"InfluxDB URL: {URL}")
    print(f"Organization: {ORG}")
    print(f"Bucket: {BUCKET}")
    print(f"Result folder: {RESULT_DIR}")
    print(f"Window records: {len(window_points)}")
    print(f"Scenario summary records: {len(summary_points)}")
    print(f"Validation records: {len(validation_points)}")
    print("Connecting and writing...")

    with InfluxDBClient(url=URL, token=TOKEN, org=ORG) as client:
        if not client.ping():
            raise ConnectionError(
                f"InfluxDB did not respond at {URL}. Check that InfluxDB is running."
            )

        write_api = client.write_api(write_options=SYNCHRONOUS)
        try:
            write_api.write(bucket=BUCKET, org=ORG, record=all_points)
        finally:
            write_api.close()

    print("\nSUCCESS: Simulation results written to InfluxDB.")
    print("Measurements:")
    print("  - obd_simulation_window")
    print("  - obd_simulation_scenario_summary")
    print("  - obd_simulation_validation")
    print("Use Grafana time range: Last 24 hours.")


if __name__ == "__main__":
    main()
