import pandas as pd
from pathlib import Path

# ============================================================
# PATHS
# ============================================================

DATA_DIR = Path(r"C:\OBD_DATA")
OUTPUT_FILE = DATA_DIR / "vehicle_data_clean.csv"

# ============================================================
# FILES
# ============================================================

files = {
    "coolant": DATA_DIR / "Coolant °C-data-2026-08-06 05_48_45.csv",
    "engine_load": DATA_DIR / "Engine Load vs. Speed-data-2026-08-06 05_49_28.csv",
    "fuel": DATA_DIR / "Fuel (%)-data-2026-08-06 05_48_23.csv",
    "intake_temp": DATA_DIR / "Intake °C-data-2026-08-06 05_48_59.csv",
    "load": DATA_DIR / "Load (%)-data-2026-08-06 05_48_32.csv",
    "speed": DATA_DIR / "Speed (km_h)-data-2026-08-06 05_46_51.csv",
    "torque": DATA_DIR / "Torque (%)-data-2026-08-06 05_48_39.csv",
}

# ============================================================
# HELPER FUNCTION
# ============================================================

def load_csv(path):
    print(f"Loading: {path.name}")

    df = pd.read_csv(path)

    # Normalize column names
    df.columns = [str(c).strip() for c in df.columns]

    # Find timestamp column
    time_col = None

    for col in df.columns:
        if col.lower() == "time":
            time_col = col
            break

    if time_col is None:
        raise ValueError(f"No time column found in {path.name}")

    df["timestamp"] = pd.to_datetime(
        df[time_col],
        errors="coerce"
    )

    df = df.drop(columns=[time_col])

    return df


# ============================================================
# LOAD INDIVIDUAL DATASETS
# ============================================================

coolant = load_csv(files["coolant"])
engine_load = load_csv(files["engine_load"])
fuel = load_csv(files["fuel"])
intake = load_csv(files["intake_temp"])
load = load_csv(files["load"])
speed = load_csv(files["speed"])
torque = load_csv(files["torque"])


# ============================================================
# SELECT AND RENAME PARAMETERS
# ============================================================

coolant = coolant[
    ["timestamp", "S01PID05_EngineCoolantTemp"]
].rename(
    columns={
        "S01PID05_EngineCoolantTemp": "coolant_temp"
    }
)

engine_load = engine_load[
    ["timestamp", "EngineLoad"]
].rename(
    columns={
        "EngineLoad": "engine_load"
    }
)

fuel = fuel[
    ["timestamp", "_col1"]
].rename(
    columns={
        "_col1": "fuel"
    }
)

intake = intake[
    ["timestamp", "S01PID0F_IntakeAirTemperature"]
].rename(
    columns={
        "S01PID0F_IntakeAirTemperature": "intake_temp"
    }
)

load = load[
    ["timestamp", "_col1"]
].rename(
    columns={
        "_col1": "load_percent"
    }
)

torque = torque[
    ["timestamp", "_col1"]
].rename(
    columns={
        "_col1": "torque"
    }
)

speed = speed[
    ["timestamp", "AVG_speedkmh"]
].rename(
    columns={
        "AVG_speedkmh": "vehicle_speed"
    }
)


# ============================================================
# SORT BY TIME
# ============================================================

datasets = [
    engine_load,
    speed,
    torque,
    coolant,
    intake,
    fuel,
    load,
]

for df in datasets:
    df.sort_values("timestamp", inplace=True)


# ============================================================
# CREATE MASTER TIMELINE
# ============================================================

master = engine_load[["timestamp"]].copy()

for df in [speed, torque, coolant, intake, fuel, load]:

    master = pd.merge_asof(
        master.sort_values("timestamp"),
        df.sort_values("timestamp"),
        on="timestamp",
        direction="nearest",
        tolerance=pd.Timedelta("30s")
    )


# ============================================================
# REMOVE DUPLICATES
# ============================================================

master = master.drop_duplicates(
    subset=["timestamp"]
)

master = master.sort_values(
    "timestamp"
).reset_index(drop=True)


# ============================================================
# NUMERIC CONVERSION
# ============================================================

numeric_columns = [
    "engine_load",
    "vehicle_speed",
    "torque",
    "coolant_temp",
    "intake_temp",
    "fuel",
    "load_percent",
]

for col in numeric_columns:
    if col in master.columns:
        master[col] = pd.to_numeric(
            master[col],
            errors="coerce"
        )


# ============================================================
# DISPLAY INFORMATION
# ============================================================

print("\n==========================================")
print("CLEAN DATASET")
print("==========================================")

print("\nColumns:")
print(master.columns.tolist())

print("\nNumber of rows:")
print(len(master))

print("\nTime range:")

if len(master) > 0:
    print("Start:", master["timestamp"].min())
    print("End:  ", master["timestamp"].max())

print("\nMissing values:")
print(master.isna().sum())

print("\nFirst 10 rows:")
print(master.head(10))


# ============================================================
# SAVE
# ============================================================

master.to_csv(
    OUTPUT_FILE,
    index=False
)

print("\n==========================================")
print("Saved clean dataset:")
print(OUTPUT_FILE)
print("==========================================")
