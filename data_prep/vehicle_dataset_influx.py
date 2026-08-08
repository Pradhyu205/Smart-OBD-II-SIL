import os
from pathlib import Path

import pandas as pd
from influxdb_client import InfluxDBClient, Point
from influxdb_client.client.write_api import SYNCHRONOUS


# ============================================================
# CONFIGURATION
# ============================================================

DATA_DIR = Path(r"C:\OBD_DATA")
OUTPUT_FILE = DATA_DIR / "vehicle_data_clean.csv"

# Source CSV files. The names must match your files exactly.
FILES = {
    "coolant": DATA_DIR / "Coolant °C-data-2026-08-06 05_48_45.csv",
    "engine_load": DATA_DIR / "Engine Load vs. Speed-data-2026-08-06 05_49_28.csv",
    "fuel": DATA_DIR / "Fuel (%)-data-2026-08-06 05_48_23.csv",
    "intake_temp": DATA_DIR / "Intake °C-data-2026-08-06 05_48_59.csv",
    "load": DATA_DIR / "Load (%)-data-2026-08-06 05_48_32.csv",
    "speed": DATA_DIR / "Speed (km_h)-data-2026-08-06 05_46_51.csv",
    "torque": DATA_DIR / "Torque (%)-data-2026-08-06 05_48_39.csv",
}

# ============================================================
# INFLUXDB CONFIGURATION
# ============================================================

INFLUX_URL = "http://localhost:8086"

# Set before running (PowerShell):  $env:INFLUX_TOKEN = "<write token>"  -- never commit it.
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN", "")

INFLUX_ORG = "automobile_project"

INFLUX_BUCKET = "vehicle_data"

BATCH_SIZE = 500
MATCH_TOLERANCE = "30s"


# ============================================================
# CSV LOADING HELPERS
# ============================================================

def load_csv(path: Path) -> pd.DataFrame:
    """Load a source CSV and normalize its timestamp column."""
    print(f"Loading: {path.name}")

    if not path.exists():
        raise FileNotFoundError(
            f"Source CSV not found: {path}\n"
            "Check DATA_DIR and the filename in FILES."
        )

    df = pd.read_csv(path)
    df.columns = [str(column).strip() for column in df.columns]

    time_col = next(
        (column for column in df.columns if column.lower() == "time"),
        None,
    )
    if time_col is None:
        raise ValueError(f"No 'Time' column found in {path.name}")

    df["timestamp"] = pd.to_datetime(df[time_col], errors="coerce", utc=True)
    df = df.drop(columns=[time_col])
    df = df.dropna(subset=["timestamp"])
    df = df.sort_values("timestamp").reset_index(drop=True)

    # merge_asof requires sorted timestamps and works best when each
    # input has one row per timestamp. Average duplicate timestamps.
    value_columns = [column for column in df.columns if column != "timestamp"]
    if value_columns:
        for column in value_columns:
            df[column] = pd.to_numeric(df[column], errors="coerce")
        df = df.groupby("timestamp", as_index=False)[value_columns].mean()

    return df


def select_and_rename(
    df: pd.DataFrame,
    source_column: str,
    output_column: str,
    filename: str,
) -> pd.DataFrame:
    """Select a required parameter column and rename it."""
    if source_column not in df.columns:
        raise ValueError(
            f"Expected column '{source_column}' was not found in {filename}.\n"
            f"Available columns: {df.columns.tolist()}"
        )

    return df[["timestamp", source_column]].rename(
        columns={source_column: output_column}
    )


# ============================================================
# DATASET CREATION
# ============================================================

def create_dataset() -> pd.DataFrame:
    loaded = {
        name: load_csv(path)
        for name, path in FILES.items()
    }

    coolant = select_and_rename(
        loaded["coolant"],
        "S01PID05_EngineCoolantTemp",
        "coolant_temp",
        FILES["coolant"].name,
    )
    engine_load = select_and_rename(
        loaded["engine_load"],
        "EngineLoad",
        "engine_load",
        FILES["engine_load"].name,
    )
    fuel = select_and_rename(
        loaded["fuel"],
        "_col1",
        "fuel",
        FILES["fuel"].name,
    )
    intake = select_and_rename(
        loaded["intake_temp"],
        "S01PID0F_IntakeAirTemperature",
        "intake_temp",
        FILES["intake_temp"].name,
    )
    load = select_and_rename(
        loaded["load"],
        "_col1",
        "load_percent",
        FILES["load"].name,
    )
    torque = select_and_rename(
        loaded["torque"],
        "_col1",
        "torque",
        FILES["torque"].name,
    )
    speed = select_and_rename(
        loaded["speed"],
        "AVG_speedkmh",
        "vehicle_speed",
        FILES["speed"].name,
    )

    # Start with the engine-load timeline, as in your original script.
    master = engine_load[["timestamp", "engine_load"]].copy()

    # Align each parameter to the nearest engine-load timestamp within
    # the configured tolerance. Increase/decrease MATCH_TOLERANCE only
    # after checking the actual sampling intervals.
    for parameter_df in [
        speed, torque, coolant, intake, fuel, load
    ]:
        master = pd.merge_asof(
            master.sort_values("timestamp"),
            parameter_df.sort_values("timestamp"),
            on="timestamp",
            direction="nearest",
            tolerance=pd.Timedelta(MATCH_TOLERANCE),
        )

    master = (
        master.drop_duplicates(subset=["timestamp"])
        .sort_values("timestamp")
        .reset_index(drop=True)
    )

    numeric_columns = [
        "engine_load",
        "vehicle_speed",
        "torque",
        "coolant_temp",
        "intake_temp",
        "fuel",
        "load_percent",
    ]

    for column in numeric_columns:
        master[column] = pd.to_numeric(master[column], errors="coerce")

    # Save the merged dataset, including rows with missing parameters,
    # so data loss can be inspected. The upload stage separately skips
    # rows that do not have all required numeric values.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    master.to_csv(OUTPUT_FILE, index=False)

    print("\n" + "=" * 60)
    print("DATASET CREATED")
    print("=" * 60)
    print("Saved to:", OUTPUT_FILE)
    print("Rows:", len(master))
    print("Columns:", master.columns.tolist())

    if not master.empty:
        print("Start:", master["timestamp"].min())
        print("End:  ", master["timestamp"].max())

    print("\nMissing values:")
    print(master[numeric_columns].isna().sum())

    return master


# ============================================================
# INFLUXDB UPLOAD
# ============================================================

def upload_to_influxdb(master: pd.DataFrame) -> None:
    """Write complete vehicle records to InfluxDB 2.x."""
    if not INFLUX_TOKEN:
        raise RuntimeError(
            "INFLUX_TOKEN is not set. Set it in the same Command Prompt "
            "session before running this script."
        )
    if not INFLUX_ORG:
        raise RuntimeError(
            "INFLUX_ORG is not set. Set it to your InfluxDB organization."
        )

    numeric_columns = [
        "engine_load",
        "vehicle_speed",
        "torque",
        "coolant_temp",
        "intake_temp",
        "fuel",
        "load_percent",
    ]

    upload_df = master.copy()
    upload_df["timestamp"] = pd.to_datetime(
        upload_df["timestamp"], errors="coerce", utc=True
    )
    upload_df = upload_df.dropna(subset=["timestamp"])

    for column in numeric_columns:
        upload_df[column] = pd.to_numeric(
            upload_df[column], errors="coerce"
        )

    # Avoid writing incomplete or non-finite records.
    upload_df = upload_df.dropna(subset=numeric_columns)
    for column in numeric_columns:
        upload_df = upload_df[
            upload_df[column].map(lambda value: pd.notna(value) and abs(value) != float("inf"))
        ]

    upload_df = upload_df.sort_values("timestamp").reset_index(drop=True)

    print("\n" + "=" * 60)
    print("INFLUXDB UPLOAD")
    print("=" * 60)
    print("URL:", INFLUX_URL)
    print("Organization:", INFLUX_ORG)
    print("Bucket:", INFLUX_BUCKET)
    print("Valid records:", len(upload_df))

    if upload_df.empty:
        print("No complete rows are available to upload.")
        return

    uploaded = 0

    with InfluxDBClient(
        url=INFLUX_URL,
        token=INFLUX_TOKEN,
        org=INFLUX_ORG,
        timeout=30_000,
    ) as client:
        write_api = client.write_api(write_options=SYNCHRONOUS)

        for start in range(0, len(upload_df), BATCH_SIZE):
            batch = upload_df.iloc[start : start + BATCH_SIZE]
            points = []

            for row in batch.itertuples(index=False):
                point = (
                    Point("vehicle_data")
                    .field("engine_load", float(row.engine_load))
                    .field("vehicle_speed", float(row.vehicle_speed))
                    .field("torque", float(row.torque))
                    .field("coolant_temp", float(row.coolant_temp))
                    .field("intake_temp", float(row.intake_temp))
                    .field("fuel", float(row.fuel))
                    .field("load_percent", float(row.load_percent))
                    .time(row.timestamp.to_pydatetime())
                )
                points.append(point)

            # Synchronous mode raises an exception if a write fails.
            write_api.write(
                bucket=INFLUX_BUCKET,
                org=INFLUX_ORG,
                record=points,
            )

            uploaded += len(points)
            print(f"Submitted {uploaded}/{len(upload_df)} records")

    print("\nUpload completed successfully.")
    print("Measurement: vehicle_data")
    print("Records submitted:", uploaded)
    print(
        "Note: InfluxDB identifies points by measurement, tag set, and timestamp. "
        "Re-uploading the same timestamps can merge/overwrite matching fields."
    )


# ============================================================
# MAIN
# ============================================================

def main() -> None:
    master = create_dataset()
    upload_to_influxdb(master)


if __name__ == "__main__":
    main()
