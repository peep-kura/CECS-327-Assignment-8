"""Builds sources, metadata-derived sensors and the engine."""
from datetime import datetime, timezone

from .db import PostgresSource
from .demo_source import ACCOUNTS, DemoSource
from .engine import Engine
from .metadata import build_sensors
from .timeseries import to_utc


def build_engine(cfg, demo=False):
    now = datetime.now(timezone.utc)
    sharing = None
    if demo:
        from datetime import timedelta
        sharing = now - timedelta(days=10)
        cfg["house_accounts"] = dict(ACCOUNTS)
        sources = {h: DemoSource(h, sharing) for h in cfg["houses"]}
    else:
        sources = {h: PostgresSource(h, hc, cfg["schema"]) for h, hc in cfg["houses"].items()}
        if cfg.get("sharing_start_utc"):
            sharing = to_utc(cfg["sharing_start_utc"])
    records, topics = [], {}
    for h, src in sources.items():
        try:
            records += src.fetch_metadata()
            for uid, topic in src.fetch_topics():
                topics.setdefault(uid, topic)
        except Exception as exc:
            print(f"[warn] could not read House {h}'s database: {exc}")
    sensors, warnings = build_sensors(records, topics, cfg)
    for w in warnings:
        print(f"[warn] {w}")
    if not sensors:
        raise RuntimeError("No usable sensors found (check house_accounts / sensor_rules in the config).")
    if sharing is None:  # forward-only sharing: earliest peer row in the local DB marks T_share
        local = cfg["local_house"]
        peer_boards = sorted({s.board_uid for s in sensors.values() if s.house != local})
        first = sources[local].min_time(peer_boards)
        if first is None:
            raise RuntimeError("No replicated peer data in the local DB yet - enable sharing in DataNiz, "
                               "or set sharing_start_utc in the config.")
        sharing = to_utc(first)
    print(f"[init] local house: {cfg['local_house']}   sharing start (UTC): {sharing.isoformat()}")
    for s in sensors.values():
        print(f"  House {s.house} {'(shared)' if s.shared else '(own)   '} {s.kind:<12} {s.device_name} / {s.name} [{s.unit}]")
    return Engine(cfg, sources, sensors, sharing)