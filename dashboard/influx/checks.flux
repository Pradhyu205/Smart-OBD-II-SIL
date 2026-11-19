// OBD-II simulation integrity checks
// Expected CSV: 217 total windows = 31 windows for each of A0-A6.
// speed_mean is used as the canonical one-record-per-window field.

// CHECK 1: Window count per scenario (expected: 31 for every scenario).
from(bucket: "simulation_test")
    |> range(start: -30d)
    |> filter(fn: (r) =>
        r._measurement == "obd_simulation_window" and
        r._field == "speed_mean"
    )
    |> group(columns: ["scenario_id"])
    |> count(column: "_value")
    |> keep(columns: ["scenario_id", "_value"])
    |> sort(columns: ["scenario_id"])
    |> yield(name: "windows_per_scenario")

// CHECK 2: Total windows across all scenarios (expected: 217).
from(bucket: "simulation_test")
    |> range(start: -30d)
    |> filter(fn: (r) =>
        r._measurement == "obd_simulation_window" and
        r._field == "speed_mean"
    )
    |> group()
    |> count(column: "_value")
    |> keep(columns: ["_value"])
    |> yield(name: "total_windows")

// CHECK 3: Schema/integrity table.
// Each scenario-field pair should normally contain 31 points.
// This reveals missing fields or uneven writes.
from(bucket: "simulation_test")
    |> range(start: -30d)
    |> filter(fn: (r) =>
        r._measurement == "obd_simulation_window"
    )
    |> group(columns: ["scenario_id", "_field"])
    |> count(column: "_value")
    |> keep(columns: ["scenario_id", "_field", "_value"])
    |> sort(columns: ["_field", "scenario_id"])
    |> yield(name: "field_counts_by_scenario")
