"""Synthetic in-memory 'databases' so the system runs without DataNiz (--demo).

Each DemoSource models ONE house's database and enforces forward-only
sharing: it returns the other house's data only for ts >= sharing_start.
"""
import math
import zlib
from datetime import datetime, timezone

STEP = 300  # seconds between samples

NAMES = {
    "fridge": ("Kitchen Fridge Moisture Sensor", "Moisture Sensor", "Fridge Moisture"),
    "dishwasher": ("Dishwasher Water Sensor", "Water Flow Sensor", "Water Volume (L)"),
    "electricity": ("Main Ammeter", "Ammeter", "Ammeter Current (A)"),
}


def demo_devices():
    devs = []
    for h in "AB":
        for kind, (name, typ, key) in NAMES.items():
            devs.append({"uid": f"{h}-{kind}-01", "house": h, "kind": kind,
                         "assetName": f"House {h} {name}", "assetType": typ,
                         "customAttributes": {"house": h}, "key": key})
    return devs


def _noise(uid, i):
    return (zlib.crc32(f"{uid}{i}".encode()) % 1000) / 1000 - 0.5


def _value(dev, ts):
    i = int(ts.timestamp()) // STEP
    h = dev["house"]
    hour = ts.hour + ts.minute / 60
    if dev["kind"] == "fridge":
        return round(38 + (3 if h == "B" else 0) + 3 * math.sin(i / 36) + _noise(dev["uid"], i), 2)
    if dev["kind"] == "dishwasher":
        slot = (int(ts.timestamp()) % (8 * 3600)) // STEP      # one cycle every 8 h, 6 samples long
        return round((2.0 if h == "A" else 2.6) + 0.2 * _noise(dev["uid"], i), 2) if slot < 6 else 0.0
    base = 4.0 if h == "A" else 6.0
    return round(base + 1.5 * math.sin((hour - 8) / 24 * 2 * math.pi) + _noise(dev["uid"], i), 3)


class DemoSource:
    def __init__(self, house, sharing_start):
        self.house = house
        self.sharing_start = sharing_start
        self.devs = {d["uid"]: d for d in demo_devices()}

    def fetch_metadata(self):
        return [{"assetUid": d["uid"], "assetName": d["assetName"], "assetType": d["assetType"],
                 "customAttributes": d["customAttributes"]} for d in self.devs.values()]

    def fetch_readings(self, uids, start, end):
        out = []
        t = math.ceil(start.timestamp() / STEP) * STEP
        while t < end.timestamp():
            ts = datetime.fromtimestamp(t, tz=timezone.utc)
            for uid in uids:
                d = self.devs[uid]
                if d["house"] != self.house and ts < self.sharing_start:
                    continue  # forward-only replication
                out.append((uid, ts, {"asset_uid": uid, d["key"]: _value(d, ts)}))
            t += STEP
        return out
