"""Print the metadata and a few payloads from a database so you can fill config.json.

    HOUSE_A_DSN=postgres://... python tools/discover_metadata.py --house A
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from datetime import datetime, timedelta, timezone

from iot.config import load_config
from iot.db import PostgresSource
from iot.metadata import build_devices


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--house", default="A")
    a = ap.parse_args()
    cfg = load_config(a.config)
    src = PostgresSource(a.house, cfg["houses"][a.house], cfg["schema"])
    recs = src.fetch_metadata()
    print(f"{len(recs)} metadata rows. Columns: {sorted(recs[0]) if recs else '-'}")
    for r in recs:
        print(r)
    print("\nClassified devices:")
    for d in build_devices(recs, cfg).values():
        print(d)
    now = datetime.now(timezone.utc)
    uids = [d.uid for d in build_devices(recs, cfg).values()]
    print("\nSample payloads:")
    for row in src.fetch_readings(uids, now - timedelta(hours=1), now)[:5]:
        print(row)


if __name__ == "__main__":
    main()
