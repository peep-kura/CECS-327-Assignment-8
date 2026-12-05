"""Show what the code sees in a database: classified sensors, owners and sample rows.

    export HOUSE_A_DSN='postgresql://...'
    python tools/discover_metadata.py --config config.json --house A
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from iot.config import load_config
from iot.db import PostgresSource
from iot.metadata import build_sensors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--house", default="A")
    a = ap.parse_args()
    cfg = load_config(a.config)
    src = PostgresSource(a.house, cfg["houses"][a.house], cfg["schema"])
    recs, topics = src.fetch_metadata(), dict(src.fetch_topics())
    print(f"{len(recs)} metadata rows; boards seen in data and their topics:")
    for uid, t in topics.items():
        print(f"  {uid}  {t}")
    sensors, warnings = build_sensors(recs, topics, cfg)
    print("\nClassified sensors:")
    for s in sensors.values():
        print(f"  House {s.house} {s.kind:<12} {s.device_name} / {s.name} [{s.unit}] range {s.vmin}-{s.vmax}")
    for w in warnings:
        print("WARNING:", w)
    now = datetime.now(timezone.utc)
    boards = sorted({s.board_uid for s in sensors.values()})
    print("\nSample rows (last hour):")
    for row in src.fetch_readings(boards, now - timedelta(hours=1), now)[:4]:
        print(row)
    print("\nEarliest reading per board:", {b[:7]: src.min_time([b]) for b in boards})


if __name__ == "__main__":
    main()