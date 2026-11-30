"""Builds sources, metadata-derived devices and the engine."""
from datetime import datetime, timedelta, timezone

from .db import PostgresSource
from .demo_source import DemoSource
from .engine import Engine
from .metadata import build_devices
from .timeseries import to_utc


def detect_sharing_start(sources, devices, local, now):
    """Forward-only sharing: the earliest peer row in the local DB marks T_share."""
    peer = [d.uid for d in devices.values() if d.house != local]
    rows = sources[local].fetch_readings(peer, now - timedelta(days=90), now)
    if not rows:
        raise RuntimeError("No replicated peer data found in the local DB - is sharing enabled? "
                           "Set sharing_start_utc in the config.")
    return min(to_utc(ts) for _, ts, _ in rows)


def build_engine(cfg, demo=False):
    now = datetime.now(timezone.utc)
    if demo:
        sharing = now - timedelta(days=10)
        sources = {h: DemoSource(h, sharing) for h in cfg["houses"]}
    else:
        sources = {h: PostgresSource(h, hc, cfg["schema"]) for h, hc in cfg["houses"].items()}
        sharing = to_utc(cfg["sharing_start_utc"]) if cfg.get("sharing_start_utc") else None
    records = []
    for h in sources:
        try:
            records += sources[h].fetch_metadata()
        except Exception as exc:
            print(f"[warn] could not read metadata from House {h}: {exc}")
    devices = build_devices(records, cfg)
    if not devices:
        raise RuntimeError("No usable devices found in metadata (check device_rules / device_house in the config).")
    if sharing is None:
        sharing = detect_sharing_start(sources, devices, cfg["local_house"], now)
    print(f"[init] devices: {len(devices)}, sharing start: {sharing.isoformat()}")
    for d in devices.values():
        print(f"  {d.uid:<24} {d.kind:<12} House {d.house} {'(shared)' if d.shared else '(own)'}  {d.name}")
    return Engine(cfg, sources, devices, sharing)
