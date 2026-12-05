"""DataNiz metadata (device > board > sensor tree) -> classified Sensor objects.

Each metadata row is a DEVICE; customAttributes holds the tree
device -> BOARD(s) -> SENSOR(s) with name, unit, minValue, maxValue.
Readings in the virtual table are stored per BOARD (payload.asset_uid) and the
payload keys are the sensor names.  The owning house comes from the DataNiz
topic prefix (the owner's account), with config / metadata overrides.
"""
import json
import re
from dataclasses import dataclass


@dataclass
class Sensor:
    uid: str
    name: str          # key of this sensor inside the board's payload
    unit: str
    vmin: float
    vmax: float
    kind: str          # moisture | water | electricity
    board_uid: str
    board_name: str
    device_uid: str
    device_name: str
    asset_type: str
    house: str         # "A" | "B"
    shared: bool       # True when the sensor belongs to the other house than the server's local house


def _obj(x):
    if isinstance(x, str):
        try:
            x = json.loads(x)
        except ValueError:
            return {}
    return x if isinstance(x, dict) else {}


def classify(asset_type, name, unit, rules):
    fields = {"asset_type": asset_type or "", "name": name or "", "unit": unit or ""}
    for rule in rules:
        checks = {k: v for k, v in rule.items() if k != "kind"}
        if all(re.search(rx, fields[k], re.I) for k, rx in checks.items()):
            return rule["kind"]
    return None


def owner_house(account, cfg):
    """Map an account (the topic prefix) to a house id."""
    accounts = {h: (a or "").strip().lower() for h, a in cfg["house_accounts"].items()}
    acc = (account or "").strip().lower()
    for h, a in accounts.items():
        if a and a == acc:
            return h
    free = [h for h, a in accounts.items() if not a]
    if len(free) == 1 and acc and acc not in accounts.values():
        return free[0]
    return None


def build_sensors(records, topics, cfg):
    """records: metadata rows from all DBs. topics: {board_uid: topic}. Returns ({uid: Sensor}, warnings)."""
    sensors, warnings, seen = {}, [], set()
    for rec in records:
        dev_uid = rec.get("assetUid")
        if not dev_uid or dev_uid in seen:
            continue
        seen.add(dev_uid)
        asset_type = rec.get("assetType") or ""
        dev = _obj(rec.get("customAttributes"))
        extra = {k.lower(): v for k, v in _obj(dev.get("additionalMetadata")).items()}
        for board in dev.get("children", []):
            b_uid, b = board.get("assetUid"), _obj(board.get("customAttributes"))
            house = cfg["device_house"].get(b_uid) or cfg["device_house"].get(dev_uid)
            house = house or (str(extra.get("house", "")).upper() or None)
            if house not in cfg["houses"]:
                house = owner_house(str(topics.get(b_uid, "")).split("/")[0], cfg)
            if house is None:
                warnings.append(f"board {b.get('name')} ({b_uid}) of {dev.get('name')}: owner unknown "
                                f"(no rows yet or account not in house_accounts) - skipped")
                continue
            for s in b.get("children", []):
                a = _obj(s.get("customAttributes"))
                kind = classify(asset_type, a.get("name"), a.get("unit"), cfg["sensor_rules"])
                if kind is None:
                    continue
                sensors[s["assetUid"]] = Sensor(
                    uid=s["assetUid"], name=a.get("name", ""), unit=a.get("unit", ""),
                    vmin=float(a.get("minValue", 0)), vmax=float(a.get("maxValue", 0)), kind=kind,
                    board_uid=b_uid, board_name=b.get("name", ""), device_uid=dev_uid,
                    device_name=dev.get("name", ""), asset_type=asset_type, house=house,
                    shared=house != cfg["local_house"])
    return sensors, warnings