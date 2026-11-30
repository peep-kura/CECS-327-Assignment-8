"""DataNiz metadata -> Device objects (type, house, local/shared)."""
import json
import re
from dataclasses import dataclass

ALIASES = {
    "uid": ["assetUid", "asset_uid", "uid"],
    "name": ["assetName", "asset_name", "name", "boardName", "board_name"],
    "type": ["assetType", "asset_type", "type"],
    "attrs": ["customAttributes", "custom_attributes", "attributes"],
}


@dataclass
class Device:
    uid: str
    name: str
    dtype: str
    kind: str      # fridge | dishwasher | electricity
    house: str     # "A" | "B"
    shared: bool   # True if owned by the OTHER house than the server's local house


def _pick(rec, key):
    for a in ALIASES[key]:
        if rec.get(a) not in (None, ""):
            return rec[a]
    return None


def _attrs(rec):
    a = _pick(rec, "attrs")
    if isinstance(a, str):
        try:
            a = json.loads(a)
        except ValueError:
            return {}
    return a if isinstance(a, dict) else {}


def _house(rec, uid, text, cfg):
    if uid in cfg["device_house"]:
        return cfg["device_house"][uid]
    attrs = {k.lower(): v for k, v in _attrs(rec).items()}
    for k in ("house", "owner_house", "home"):
        v = str(attrs.get(k, "")).strip().upper()
        if v in cfg["houses"]:
            return v
    for h, pat in cfg["house_patterns"].items():
        if re.search(pat, text, re.I):
            return h
    return None


def build_devices(records, cfg):
    """records: metadata rows from every database. Returns {uid: Device}."""
    devices = {}
    for rec in records:
        uid = _pick(rec, "uid")
        if uid is None or uid in devices:
            continue
        name, dtype = str(_pick(rec, "name") or ""), str(_pick(rec, "type") or "")
        text = f"{name} {dtype} {json.dumps(_attrs(rec))}"
        kind = next((k for k, rx in cfg["device_rules"] if re.search(rx, text, re.I)), None)
        house = _house(rec, uid, text, cfg)
        if kind and house:
            devices[uid] = Device(uid, name, dtype, kind, house, house != cfg["local_house"])
    return devices
