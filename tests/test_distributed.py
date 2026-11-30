"""Run: python -m unittest discover -s tests   (no database needed)"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from iot.common import match_query
from iot.config import load_config
from iot.demo_source import DemoSource
from iot.engine import Engine
from iot.metadata import build_devices
from iot.timeseries import Reading, TimeSeries

NOW = datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc)
SHARE = NOW - timedelta(days=10)


def make_engine(local="A"):
    cfg = load_config()
    cfg["local_house"] = local
    srcs = {h: DemoSource(h, SHARE) for h in "AB"}
    devs = build_devices(srcs["A"].fetch_metadata(), cfg)
    return Engine(cfg, srcs, devs, SHARE, now_fn=lambda: NOW)


class Tests(unittest.TestCase):
    def test_query_matching(self):
        self.assertEqual(match_query("which house consumed more electricity in the past 24 hours, and by how much"), 3)
        self.assertIsNone(match_query("what is the weather"))

    def test_metadata_classification(self):
        e = make_engine()
        self.assertEqual(e.devices["B-electricity-01"].kind, "electricity")
        self.assertTrue(e.devices["B-fridge-01"].shared)
        self.assertFalse(e.devices["A-fridge-01"].shared)

    def test_gap_fetch_only_when_window_precedes_sharing(self):
        e = make_engine()
        month = e.collect("fridge", NOW - timedelta(days=30), NOW)
        srcs = {r.src for r in month.readings("B", NOW - timedelta(days=30), NOW)}
        self.assertEqual(srcs, {"peer-original", "local-replica"})
        hour = e.collect("fridge", NOW - timedelta(hours=1), NOW)
        self.assertEqual({r.src for r in hour.readings("B", NOW - timedelta(hours=1), NOW)}, {"local-replica"})

    def test_peer_gap_is_complete_and_no_duplicates(self):
        e = make_engine()
        s = NOW - timedelta(days=30)
        rows = e.collect("fridge", s, NOW).readings("B", s, NOW)
        self.assertEqual(len(rows), 30 * 288)
        self.assertEqual(len({r.ts for r in rows}), len(rows))

    def test_local_replica_lacks_history(self):
        e = make_engine()
        s = NOW - timedelta(days=30)
        raw = e.sources["A"].fetch_readings(["B-fridge-01"], s, NOW)
        self.assertTrue(all(ts >= SHARE for _, ts, _ in raw))

    def test_all_queries_run_from_either_house(self):
        for local in "AB":
            e = make_engine(local)
            for q in (1, 2, 3):
                self.assertIn("Distributed retrieval plan", e.run(q))
        self.assertIn("House B consumed more electricity", make_engine().run(3))

    def test_timeseries_merge_dedupe(self):
        ts = TimeSeries()
        t0 = NOW
        ts.add([Reading(t0 + timedelta(minutes=i), i, "x") for i in (0, 2, 4)])
        ts.add([Reading(t0 + timedelta(minutes=i), i, "y") for i in (1, 2, 3)])
        self.assertEqual([r.value for r in ts.window(t0, t0 + timedelta(hours=1))], [0, 1, 2, 3, 4])
        self.assertEqual(ts.window(t0, t0 + timedelta(hours=1))[2].src, "x")


if __name__ == "__main__":
    unittest.main()
