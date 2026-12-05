"""Synthetic in-memory 'databases' shaped like real DataNiz data (--demo / tests).

Each DemoSource models ONE house's database and enforces forward-only sharing:
it returns the other house's boards only for ts >= sharing_start.
"""
import math
import zlib
from datetime import datetime, timezone

STEP = 300  # seconds between samples
ACCOUNTS = {"A": "house-a@demo.edu", "B": "house-b@demo.edu"}

LAYOUT = [  # key, asset type, device name, board name, topic suffix, sensors (name, unit, min, max)
    ("fridge1", "Smart Refrigerator", "SmartRefrigerator1", "Fridge1_Arduino", "home/kitchen/fridge1",
     [("Fridge1_Thermistor", "C", -10, 60), ("Fridge1_Ammeter", "A", 0, 10),
      ("Moisture Meter - Fridge1_Moisture_Meter", "Volts", 0, 40)]),
    ("dish", "Smart Dishwasher", "dishwasher", "SmartDishwasher", "home/kitchen/dishwasher",
     [("Dishwasher_Water", "L", 0, 30), ("Dishwasher_Ammeter", "A", 0, 15)]),
]


def _noise(key, i):
    return (zlib.crc32(f"{key}{i}".encode()) % 1000) / 1000 - 0.5


def _value(house, board_key, sensor, ts):
    i = int(ts.timestamp()) // STEP
    b = 1.5 if house == "B" else 0.0
    n = _noise(f"{house}{sensor}", i)
    if "Moisture" in sensor:
        return 20 + 4 * (house == "B") + 3 * math.sin(i / 36) + 2 * n
    if "Thermistor" in sensor:
        return 5 + n
    if "Ammeter" in sensor:
        return (3.0 if board_key == "fridge1" else 5.0) + b + 0.5 * n + 0.8 * math.sin((ts.hour - 8) / 24 * 2 * math.pi)
    return 13 + 3 * (house == "B") + 2 * n  # water, litres per cycle


def _boards():
    out = {}
    for h in "AB":
        for key, _t, _d, bname, suffix, sensors in LAYOUT:
            out[f"{h}-{key}-brd"] = (h, key, f"{ACCOUNTS[h]}/{suffix}", bname, [s[0] for s in sensors])
    return out


def _metadata():
    recs = []
    for h in "AB":
        for key, atype, dname, bname, _suffix, sensors in LAYOUT:
            kids = [{"assetUid": f"{h}-{key}-s{i}", "parentAssetUid": f"{h}-{key}-brd",
                     "customAttributes": {"type": "SENSOR", "name": n, "unit": u, "minValue": lo, "maxValue": hi}}
                    for i, (n, u, lo, hi) in enumerate(sensors)]
            recs.append({"assetUid": f"{h}-{key}-dev", "parentAssetUid": None, "assetType": atype,
                         "customAttributes": {"type": "DEVICE", "name": f"{dname}", "additionalMetadata": {},
                                              "children": [{"assetUid": f"{h}-{key}-brd",
                                                            "parentAssetUid": f"{h}-{key}-dev",
                                                            "customAttributes": {"type": "BOARD", "name": bname,
                                                                                 "children": kids}}]}})
    return recs


class DemoSource:
    def __init__(self, house, sharing_start):
        self.house, self.sharing_start, self.boards = house, sharing_start, _boards()

    def fetch_metadata(self):
        return _metadata()

    def fetch_topics(self):
        return [(uid, b[2]) for uid, b in self.boards.items()]

    def min_time(self, uids):
        return self.sharing_start if any(self.boards[u][0] != self.house for u in uids) else None

    def fetch_readings(self, uids, start, end):
        out = []
        t = math.ceil(start.timestamp() / STEP) * STEP
        while t < end.timestamp():
            ts = datetime.fromtimestamp(t, tz=timezone.utc)
            for uid in uids:
                h, key, topic, bname, names = self.boards[uid]
                if h != self.house and ts < self.sharing_start:
                    continue  # forward-only replication
                payload = {"timestamp": str(int(t)), "topic": topic, "asset_uid": uid, "board_name": bname}
                payload.update({n: f"{_value(h, key, n, ts):.4f}" for n in names})
                out.append((uid, ts, payload))
            t += STEP
        return out