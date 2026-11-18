"""
Replay evaluated OBD simulation windows into InfluxDB as live-arriving points.

Expected input:
    window_features_and_scores.csv

The script sends all scenario rows for one window_center_s together, then waits
for --interval seconds before sending the next simulation step.

It writes to the same measurement used by the existing Grafana panels:
    obd_simulation_window

Tags:
    scenario_id, scenario_type, data_mode=live_replay

Fields:
    Numeric columns from the evaluation CSV (including RPM, speed, throttle,
    engine load, K-Means cluster, TEDA scores and anomaly flags).

Configuration:
    Put influx.env in the repo root (copy influx.env.example), or set the environment variables:
        INFLUX_URL
        INFLUX_ORG
        INFLUX_BUCKET
        INFLUX_TOKEN

This is a replay of previously calculated results, not live OBD acquisition.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from numbers import Integral, Real

import pandas as pd
from influxdb_client import InfluxDBClient, Point, WriteOptions
from influxdb_client.client.write_api import SYNCHRONOUS


ROOT = Path(__file__).resolve().parent.parent   # repo root (this file lives in src/)
DEFAULT_FILENAME = "window_features_and_scores.csv"


def load_simple_env(env_path: Path) -> None:
    """Load KEY=VALUE lines from .env without requiring python-dotenv."""
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def locate_input(user_path: str | None) -> Path:
    if user_path:
        candidate = Path(user_path).expanduser()
        if not candidate.is_absolute():
            candidate = (ROOT / candidate).resolve()
        if candidate.is_file():
            return candidate
        raise FileNotFoundError(f"Input CSV not found: {candidate}")

    candidates = [
        ROOT / "results" / "v1_1_A0-A6" / DEFAULT_FILENAME,
        ROOT / "results" / "v1_A0-A5_test1" / DEFAULT_FILENAME,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    searched = "\n".join(f"  - {p}" for p in candidates)
    raise FileNotFoundError(
        f"Could not find {DEFAULT_FILENAME}. Searched:\n{searched}\n"
        "Use --input to provide the CSV path."
    )


def as_influx_field(value):
    """Convert a pandas/numpy scalar into a valid InfluxDB field value."""
    if pd.isna(value):
        return None

    # pandas may return Python bool or numpy.bool_.
    if isinstance(value, bool) or str(type(value)).endswith("bool_'>"):
        return int(bool(value))

    if isinstance(value, Integral):
        return int(value)

    if isinstance(value, Real):
        number = float(value)
        if not math.isfinite(number):
            return None
        return number

    # Ignore strings and other non-numeric values; scenario labels are tags.
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Replay evaluated OBD windows into InfluxDB in real time."
    )
    parser.add_argument(
        "--input",
        help="CSV path. Defaults to window_features_and_scores.csv in the "
             "script folder or the known augmented results folders.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Seconds between successive window steps (default: 1.0).",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Repeat the full replay continuously until Ctrl+C.",
    )
    parser.add_argument(
        "--bucket",
        help="Override INFLUX_BUCKET from .env/environment.",
    )
    args = parser.parse_args()

    if args.interval < 0:
        parser.error("--interval must be zero or greater")

    load_simple_env(ROOT / "influx.env")

    influx_url = os.getenv("INFLUX_URL", "http://localhost:8086").strip()
    influx_org = os.getenv("INFLUX_ORG", "").strip()
    influx_bucket = (args.bucket or os.getenv("INFLUX_BUCKET", "")).strip()
    influx_token = os.getenv("INFLUX_TOKEN", "").strip()

    missing = [
        name for name, value in (
            ("INFLUX_ORG", influx_org),
            ("INFLUX_BUCKET", influx_bucket),
            ("INFLUX_TOKEN", influx_token),
        ) if not value
    ]
    if missing:
        print("ERROR: Missing configuration: " + ", ".join(missing))
        print(f"Create influx.env in the repo root using {ROOT / 'influx.env.example'}")
        return 2

    try:
        csv_path = locate_input(args.input)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}")
        return 2

    df = pd.read_csv(csv_path)

    required = {
        "scenario_id", "scenario_type", "window_center_s",
        "rpm_mean", "speed_mean", "throttle_mean", "engine_load_mean",
        "cluster_new", "global_teda_score", "global_anomaly",
        "state_teda_score", "state_anomaly",
    }
    missing_columns = sorted(required - set(df.columns))
    if missing_columns:
        print("ERROR: CSV is missing required columns:")
        for column in missing_columns:
            print(f"  - {column}")
        print(f"CSV found: {csv_path}")
        return 2

    df["window_center_s"] = pd.to_numeric(df["window_center_s"], errors="coerce")
    df = df.dropna(subset=["window_center_s", "scenario_id"]).copy()
    if df.empty:
        print("ERROR: No usable rows found in the input CSV.")
        return 2

    # Preserve the original scenario order within each 5-second window step.
    df = df.sort_values(["window_center_s", "scenario_id"], kind="stable")
    steps = list(df.groupby("window_center_s", sort=True))
    scenario_count = df["scenario_id"].nunique()

    print("=" * 66)
    print("OBD LIVE SIMULATION REPLAY")
    print("=" * 66)
    print(f"CSV:       {csv_path}")
    print(f"Rows:      {len(df)}")
    print(f"Scenarios: {scenario_count}")
    print(f"Steps:     {len(steps)}")
    print(f"Interval:  {args.interval:g} second(s)")
    print(f"Influx:    {influx_url}")
    print(f"Bucket:    {influx_bucket}")
    print("Measurement: obd_simulation_window")
    print("Mode tag:    data_mode=live_replay")
    print("-" * 66)
    print("Starting replay. Press Ctrl+C to stop.\n")

    client = InfluxDBClient(
        url=influx_url,
        token=influx_token,
        org=influx_org,
        timeout=30000,
    )

    try:
        write_api = client.write_api(write_options=SYNCHRONOUS)

        run_number = 0
        while True:
            run_number += 1
            print(f"\n--- Replay run {run_number} ---")

            for step_index, (window_center, group) in enumerate(steps, start=1):
                tick_started = time.monotonic()
                timestamp = datetime.now(timezone.utc)
                points = []

                for _, row in group.iterrows():
                    scenario_id = str(row["scenario_id"])
                    scenario_type = str(row["scenario_type"])

                    point = (
                        Point("obd_simulation_window")
                        .tag("scenario_id", scenario_id)
                        .tag("scenario_type", scenario_type)
                        .tag("data_mode", "live_replay")
                        .time(timestamp)
                    )

                    for column in df.columns:
                        if column in {"scenario_id", "scenario_type"}:
                            continue
                        # The historical bulk import stored anomaly flags as
                        # floating-point fields. InfluxDB enforces one field type
                        # per measurement/shard, so preserve that type during replay.
                        if column in {"global_anomaly", "state_anomaly"}:
                            raw_flag = row[column]
                            field_value = None if pd.isna(raw_flag) else float(raw_flag)
                        else:
                            field_value = as_influx_field(row[column])

                        if field_value is not None:
                            point.field(column, field_value)

                    points.append(point)

                if points:
                    write_api.write(
                        bucket=influx_bucket,
                        org=influx_org,
                        record=points,
                    )

                print(
                    f"Step {step_index:02d}/{len(steps)} | "
                    f"window_center_s={window_center:g} | "
                    f"sent {len(points)} scenario records",
                    flush=True,
                )

                if step_index < len(steps) or args.loop:
                    elapsed = time.monotonic() - tick_started
                    time.sleep(max(0.0, args.interval - elapsed))

            print(f"Replay run {run_number} completed: {len(df)} points sent.")

            if not args.loop:
                break

            print("Restarting replay from the first simulation step...")
            time.sleep(max(args.interval, 1.0))

        write_api.close()

    except KeyboardInterrupt:
        print("\nReplay stopped by user (Ctrl+C).")
    except Exception as exc:
        print(f"\nERROR while writing to InfluxDB: {exc}")
        return 1
    finally:
        client.close()

    print("\nReplay process finished.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
