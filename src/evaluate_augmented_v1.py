"""
Validate and evaluate Vehicle Dataset Augmented V1 with the frozen K-Means + TEDA-9 model.

Usage (Windows):
  py -m pip install pandas numpy joblib scikit-learn
  py evaluate_augmented_v1.py

Put this script beside:
  vehicle_dataset_augmented_v1.csv
  frozen_kmeans_teda9_model.joblib

The model file is inside frozen_scenario_evaluation_package.zip.
Extract that ZIP and copy frozen_kmeans_teda9_model.joblib beside this script.
"""
from pathlib import Path
import numpy as np
import pandas as pd
import joblib

ROOT = Path(__file__).resolve().parent.parent   # repo root (this file lives in src/)
INPUT = ROOT / "data" / "archive" / "vehicle_dataset_augmented_v1_A0-A5.csv"
MODEL = ROOT / "models" / "frozen_kmeans_teda9_model.joblib"
OUT = ROOT / "results" / "v1_A0-A5_test1"
WINDOW_S = 30
STEP_S = 5
MIN_SAMPLES = 24

def validate(raw):
    required = {"scenario_id", "scenario_type", "scenario_elapsed_s",
                "rpm", "speed", "throttle", "engine_load"}
    missing = required - set(raw.columns)
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")
    if raw.empty:
        raise ValueError("Input CSV is empty.")
    if raw["scenario_id"].isna().any():
        raise ValueError("scenario_id contains missing values.")

    checks = []
    for sid, g in raw.groupby("scenario_id", sort=False):
        g = g.sort_values("scenario_elapsed_s")
        t = g["scenario_elapsed_s"].to_numpy(float)
        monotonic = bool(np.all(np.diff(t) > 0))
        one_sec = bool(np.allclose(np.diff(t), 1.0))
        checks.append({
            "scenario_id": sid,
            "rows": len(g),
            "duration_s": float(t[-1] - t[0] + 1) if len(t) else 0,
            "timestamps_strictly_increasing": monotonic,
            "one_second_sampling": one_sec,
            "missing_rpm": int(g.rpm.isna().sum()),
            "missing_speed": int(g.speed.isna().sum()),
            "missing_throttle": int(g.throttle.isna().sum()),
            "missing_engine_load": int(g.engine_load.isna().sum()),
            "rpm_min": float(g.rpm.min()) if g.rpm.notna().any() else np.nan,
            "rpm_max": float(g.rpm.max()) if g.rpm.notna().any() else np.nan,
            "speed_min": float(g.speed.min()) if g.speed.notna().any() else np.nan,
            "speed_max": float(g.speed.max()) if g.speed.notna().any() else np.nan,
            "throttle_min": float(g.throttle.min()) if g.throttle.notna().any() else np.nan,
            "throttle_max": float(g.throttle.max()) if g.throttle.notna().any() else np.nan,
            "engine_load_min": float(g.engine_load.min()) if g.engine_load.notna().any() else np.nan,
            "engine_load_max": float(g.engine_load.max()) if g.engine_load.notna().any() else np.nan,
        })
    return pd.DataFrame(checks)

def extract_features(w):
    out = {}
    for signal in ["rpm", "speed", "throttle", "engine_load"]:
        values = w[signal].dropna().to_numpy(float)
        if len(values) < 2:
            continue
        out[f"{signal}_mean"] = float(np.mean(values))
        out[f"{signal}_std"] = float(np.std(values, ddof=1))
        times = w.loc[w[signal].notna(), "timestamp_s"].to_numpy(float)
        if len(times) >= 2:
            duration = times[-1] - times[0]
            if duration > 0:
                out[f"{signal}_rate"] = float((values[-1] - values[0]) / duration)
                dt = np.diff(times)
                dv = np.diff(values)
                valid = dt > 0
                out[f"{signal}_abs_rate"] = float(np.mean(np.abs(dv[valid] / dt[valid]))) if valid.any() else 0.0
            else:
                out[f"{signal}_rate"] = 0.0
                out[f"{signal}_abs_rate"] = 0.0
        out[f"{signal}_moving_avg"] = float(np.mean(values))
    return out

def score_ref(ref, x, reg):
    cov = ref["M2"] / (ref["n"] - 1)
    scale = max(float(np.trace(cov) / cov.shape[0]), 1.0)
    cov = cov + reg * scale * np.eye(cov.shape[0])
    d = x - ref["mean"]
    return float(d @ np.linalg.solve(cov, d))

def main():
    if not INPUT.exists():
        raise FileNotFoundError(f"Cannot find {INPUT.name} beside this script.")
    if not MODEL.exists():
        raise FileNotFoundError(
            "Cannot find frozen_kmeans_teda9_model.joblib. "
            "Extract frozen_scenario_evaluation_package.zip and copy the model file here."
        )
    OUT.mkdir(parents=True, exist_ok=True)
    raw = pd.read_csv(INPUT)

    validation = validate(raw)
    validation.to_csv(OUT / "validation_report.csv", index=False)
    print("\nDATA VALIDATION")
    print(validation.to_string(index=False))

    bundle = joblib.load(MODEL)
    rows = []
    for sid, seg in raw.groupby("scenario_id", sort=False):
        seg = seg.sort_values("scenario_elapsed_s").copy()
        # Rename scenario-local time to timestamp_s for the established extractor.
        seg["timestamp_s"] = seg["scenario_elapsed_s"].astype(float)
        start = float(seg.timestamp_s.min())
        end = float(seg.timestamp_s.max()) + 1.0
        ws = start
        while ws + WINDOW_S <= end + 1e-9:
            we = ws + WINDOW_S
            w = seg[(seg.timestamp_s >= ws) & (seg.timestamp_s < we)]
            if len(w) >= MIN_SAMPLES:
                f = extract_features(w)
                f.update({
                    "scenario_id": sid,
                    "scenario_type": seg.scenario_type.iloc[0],
                    "window_start_s": ws,
                    "window_end_s": we,
                    "window_center_s": ws + WINDOW_S / 2,
                    "sample_count": len(w),
                })
                rows.append(f)
            ws += STEP_S

    features = pd.DataFrame(rows)
    if features.empty:
        raise ValueError("No valid feature windows were produced.")
    needed = list(dict.fromkeys(bundle["kmeans_features"] + bundle["teda_features"]))
    missing_features = [c for c in needed if c not in features.columns]
    if missing_features:
        raise ValueError(f"Feature extraction did not produce required model features: {missing_features}")
    # Missing values are not silently imputed. Skip windows lacking required features.
    valid = features[needed].notna().all(axis=1)
    dropped = features.loc[~valid].copy()
    features = features.loc[valid].copy()
    if features.empty:
        raise ValueError("All windows were missing one or more required model features.")
    if not dropped.empty:
        dropped.to_csv(OUT / "windows_excluded_missing_features.csv", index=False)

    kmx = bundle["km_scaler"].transform(features[bundle["kmeans_features"]])
    clusters = bundle["kmeans"].predict(kmx)
    tx = bundle["teda_scaler"].transform(features[bundle["teda_features"]])

    global_scores, state_scores = [], []
    for vector, cluster in zip(tx, clusters):
        global_scores.append(score_ref(bundle["global_ref"], vector, bundle["regularization"]))
        ref = bundle["cluster_refs"].get(int(cluster))
        state_scores.append(score_ref(ref, vector, bundle["regularization"]) if ref else np.nan)

    features["cluster_new"] = clusters
    features["kmeans_centroid_distance"] = np.linalg.norm(
        kmx - bundle["kmeans"].cluster_centers_[clusters], axis=1
    )
    features["global_teda_score"] = global_scores
    features["global_anomaly"] = features.global_teda_score > bundle["threshold"]
    features["state_teda_score"] = state_scores
    features["state_anomaly"] = features.state_teda_score > bundle["threshold"]
    features.to_csv(OUT / "window_features_and_scores.csv", index=False)

    summary = features.groupby(["scenario_id", "scenario_type"], as_index=False).agg(
        windows=("scenario_id", "size"),
        global_anomaly_rate_pct=("global_anomaly", lambda v: 100 * v.mean()),
        global_score_median=("global_teda_score", "median"),
        global_score_p95=("global_teda_score", lambda v: v.quantile(.95)),
        state_anomaly_rate_pct=("state_anomaly", lambda v: 100 * v.mean()),
        state_score_median=("state_teda_score", "median"),
        state_score_p95=("state_teda_score", lambda v: v.quantile(.95)),
    )
    summary.to_csv(OUT / "scenario_summary.csv", index=False)

    metadata = {
        "input_file": INPUT.name,
        "model_file": MODEL.name,
        "window_seconds": WINDOW_S,
        "step_seconds": STEP_S,
        "minimum_samples_per_window": MIN_SAMPLES,
        "frozen_k": bundle["k"],
        "kmeans_features": bundle["kmeans_features"],
        "teda_features": bundle["teda_features"],
        "teda_threshold_squared_mahalanobis": bundle["threshold"],
        "regularization": bundle["regularization"],
        "windows_excluded_for_missing_required_features": int(len(dropped)),
        "model_retrained": False,
    }
    (OUT / "run_metadata.json").write_text(pd.Series(metadata).to_json(indent=2))
    print("\nFROZEN MODEL SCENARIO SUMMARY")
    print(summary.to_string(index=False))
    print(f"\nCompleted. Results saved in: {OUT}")

if __name__ == "__main__":
    main()
