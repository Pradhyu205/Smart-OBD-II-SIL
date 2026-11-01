# data/

Datasets are intentionally **not** committed (CSS Electronics asked that the OBD2 data pack, and files derived from it, not be shared on GitHub).

Expected local file for `src/evaluate_augmented_v1.py`:

- `vehicle_dataset_augmented_v1_1.csv` — columns `elapsed_s, rpm, speed, throttle, engine_load, coolant_temp, scenario_id, scenario_type, source_elapsed_s, scenario_elapsed_s, data_origin`; scenarios A0–A6, 180 rows (1 Hz) each.

Source data: OBD2 data pack by CSS Electronics, https://www.csselectronics.com
