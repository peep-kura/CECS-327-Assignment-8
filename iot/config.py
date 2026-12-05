"""Configuration loading (JSON file merged over defaults)."""
import copy
import json

DEFAULTS = {
    "local_house": "A",
    "timezone": "America/Los_Angeles",
    "sharing_start_utc": None,       # None -> auto-detect: earliest peer row in the local DB
    "mains_voltage": 120,            # assumption used to turn amps into kWh
    "server": {"host": "0.0.0.0", "port": 5000},
    "houses": {
        "A": {"label": "House A", "dsn_env": "HOUSE_A_DSN", "table": "sensor_data_virtual",
              "metadata_table": "sensor_data_metadata"},
        "B": {"label": "House B", "dsn_env": "HOUSE_B_DSN", "table": "sensor_data_virtual",
              "metadata_table": "sensor_data_metadata"},
    },
    # DataNiz topics start with the owner's account (e.g. "me@school.edu/home/kitchen/fridge1").
    # Fill in House A's account; any other account is House B (or fill both).
    "house_accounts": {"A": "", "B": ""},
    "device_house": {},              # optional override {device_or_board_uid: "A"|"B"}
    "schema": {"time_col": "time", "payload_col": "payload", "uid_key": "asset_uid"},
    # Sensor classification from DataNiz metadata; a rule matches when ALL its fields match.
    "sensor_rules": [
        {"kind": "electricity", "name": "ammeter|current"},
        {"kind": "electricity", "unit": "^A$"},
        {"kind": "water", "name": "water", "asset_type": "dishwasher"},
        {"kind": "moisture", "name": "moisture", "asset_type": "refrigerator|fridge"},
    ],
    # moisture meters report Volts (range from metadata); percent_of_range -> (v-min)/(max-min)*100
    "moisture": {"mode": "percent_of_range"},
    # reading_is_cycle: each dishwasher reading = litres used by one cycle.
    # grouped: runs of readings > threshold separated by a gap > cycle_gap_minutes form one cycle.
    "water": {"mode": "reading_is_cycle", "cycle_threshold": 0.0, "cycle_gap_minutes": 10, "sample_seconds": 60},
    "electricity": {"mode": "amps", "max_gap_seconds": 300, "anomaly_ratio": 1.25},
}


def _merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load_config(path=None):
    cfg = copy.deepcopy(DEFAULTS)
    if path:
        with open(path) as f:
            _merge(cfg, json.load(f))
    return cfg