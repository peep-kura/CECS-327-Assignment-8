"""Configuration loading (JSON file merged over defaults)."""
import copy
import json

DEFAULTS = {
    "local_house": "A",
    "timezone": "America/Los_Angeles",
    "sharing_start_utc": None,       # None -> auto-detect from first replicated peer row
    "mains_voltage": 120,            # assumption used to turn amps into kWh
    "server": {"host": "0.0.0.0", "port": 5000},
    "houses": {
        "A": {"label": "House A", "dsn_env": "HOUSE_A_DSN", "table": "Assignment_8_virtual",
              "metadata_table": "Assignment_8_metadata"},
        "B": {"label": "House B", "dsn_env": "HOUSE_B_DSN", "table": "Assignment_8_virtual",
              "metadata_table": "Assignment_8_metadata"},
    },
    "device_house": {},              # optional {asset_uid: "A"|"B"} override
    "schema": {"time_col": "time", "payload_col": "payload", "uid_key": "asset_uid"},
    # Metadata rules, checked in order; first regex matching name/type/attributes wins.
    "device_rules": [
        ["electricity", "ammeter|current|amp|electric|power|energy|kwh"],
        ["dishwasher", "dishwasher|water|flow"],
        ["fridge", "fridge|moisture|humid"],
    ],
    # Regexes selecting the value field inside the JSON payload.
    "value_keys": {"fridge": "moisture|humid", "dishwasher": "water|flow|volume",
                   "electricity": "current|amp|power|energy"},
    "water": {"mode": "volume_l", "cycle_threshold": 0.0, "cycle_gap_minutes": 10, "sample_seconds": 300},
    "electricity": {"mode": "amps", "max_gap_seconds": 300, "anomaly_ratio": 1.25},
    "house_patterns": {"A": "house ?a\\b", "B": "house ?b\\b"},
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
