"""Distributed query engine over a partially replicated two-house system."""
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .timeseries import Reading, TimeSeries, extract_value, to_utc

L_PER_GAL = 3.78541
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
WINDOWS = [("past hour", HOUR), ("past week", 7 * DAY), ("past month", 30 * DAY)]


class Collected:
    """Per-device series for one kind of sensor, plus the retrieval plan."""

    def __init__(self):
        self.series = {}               # uid -> TimeSeries
        self.by_house = defaultdict(list)
        self.notes = []
        self.complete = True

    def readings(self, house, start, end):
        return [r for uid in self.by_house[house] for r in self.series[uid].window(start, end)]


class Engine:
    def __init__(self, cfg, sources, devices, sharing_start, now_fn=None):
        self.cfg, self.sources, self.devices = cfg, sources, devices
        self.local = cfg["local_house"]
        self.houses = sorted(cfg["houses"])
        self.sharing_start = sharing_start
        self.tz = ZoneInfo(cfg["timezone"])
        self.now = now_fn or (lambda: datetime.now(timezone.utc))

    # ---------- formatting ----------
    def pst(self, dt):
        return dt.astimezone(self.tz).strftime("%Y-%m-%d %I:%M %p %Z")

    def label(self, h):
        return self.cfg["houses"][h]["label"]

    # ---------- distributed retrieval ----------
    def _fetch(self, kind, src, uids, start, end, tag):
        rx = self.cfg["value_keys"].get(kind)
        per = defaultdict(list)
        for uid, ts, payload in src.fetch_readings(uids, start, end):
            v = extract_value(payload, rx)
            if v is not None:
                per[uid].append(Reading(to_utc(ts), v, tag))
        return per

    def collect(self, kind, start, end):
        """Gather `kind` readings for [start, end) from the right database(s)."""
        out, ts_ = Collected(), self.sharing_start
        for house in self.houses:
            devs = [d for d in self.devices.values() if d.kind == kind and d.house == house]
            if not devs:
                out.notes.append(f"{self.label(house)}: no '{kind}' devices found in metadata")
                continue
            uids = [d.uid for d in devs]
            out.by_house[house] = uids
            parts = []  # owner's original data first so it wins on duplicate timestamps
            if house == self.local:
                parts.append(self._fetch(kind, self.sources[house], uids, start, end, "local-own"))
                out.notes.append(f"{self.label(house)} (local, owner): read from local database - complete")
            else:
                replica_from = max(start, ts_)
                if start < ts_:
                    gap_end = min(end, ts_)
                    try:
                        parts.append(self._fetch(kind, self.sources[house], uids, start, gap_end, "peer-original"))
                        out.notes.append(
                            f"{self.label(house)} (peer): window starts {self.pst(start)}, before sharing began "
                            f"({self.pst(ts_)}) -> fetched gap up to {self.pst(gap_end)} from {self.label(house)}'s original DB")
                    except Exception as exc:  # peer unreachable -> answer is partial, say so
                        out.complete = False
                        out.notes.append(f"{self.label(house)} (peer): ORIGINAL DB UNREACHABLE ({exc}); "
                                         f"pre-sharing data missing, result is PARTIAL")
                else:
                    out.notes.append(f"{self.label(house)} (peer): window fully after sharing start "
                                     f"({self.pst(ts_)}) -> local replica is complete")
                if replica_from < end:
                    parts.append(self._fetch(kind, self.sources[self.local], uids, replica_from, end, "local-replica"))
            for part in parts:
                for uid, rows in part.items():
                    out.series.setdefault(uid, TimeSeries()).add(rows)
        for h in self.houses:                      # drop devices with no rows at all
            out.by_house[h] = [u for u in out.by_house[h] if u in out.series]
        return out

    @staticmethod
    def _prov(col, houses, start, end):
        c = Counter(r.src for h in houses for r in col.readings(h, start, end))
        return ", ".join(f"{k}={v}" for k, v in sorted(c.items())) or "no rows"

    # ---------- Query 1: fridge moisture ----------
    def q_moisture(self):
        now = self.now()
        col = self.collect("fridge", now - 30 * DAY, now)
        lines = ["Average fridge moisture (relative humidity, %RH)", f"As of {self.pst(now)}", ""]
        for label, delta in WINDOWS:
            s = now - delta
            lines.append(f"{label.title()}:")
            allv = []
            for h in self.houses:
                vals = [r.value for r in col.readings(h, s, now)]
                allv += vals
                lines.append(f"  {self.label(h)}: " + (f"{statistics.fmean(vals):.2f} %RH ({len(vals)} readings)" if vals else "no data"))
            lines.append(f"  Combined: " + (f"{statistics.fmean(allv):.2f} %RH" if allv else "no data"))
            lines.append(f"  Sources: {self._prov(col, self.houses, s, now)}")
        return self._finish(lines, col)

    # ---------- Query 2: water per dishwasher cycle ----------
    def cycles(self, readings):
        w = self.cfg["water"]
        gap = timedelta(minutes=w["cycle_gap_minutes"])
        out, cur, last = [], 0.0, None
        rs = sorted(readings, key=lambda r: r.ts)
        for i, r in enumerate(rs):
            if r.value <= w["cycle_threshold"]:
                continue
            if last is not None and r.ts - last > gap:
                out.append(cur)
                cur = 0.0
            if w["mode"] == "flow_lpm":
                nxt = rs[i + 1].ts - r.ts if i + 1 < len(rs) else timedelta(seconds=w["sample_seconds"])
                cur += r.value * min(nxt, gap).total_seconds() / 60
            else:
                cur += r.value
            last = r.ts
        if last is not None:
            out.append(cur)
        return out

    def q_water(self):
        now = self.now()
        col = self.collect("dishwasher", now - 30 * DAY, now)
        lines = ["Average water per dishwasher cycle (gallons)", f"As of {self.pst(now)}", ""]
        for label, delta in WINDOWS:
            s = now - delta
            lines.append(f"{label.title()}:")
            allc = []
            for h in self.houses:
                cyc = [c for uid in col.by_house[h] for c in self.cycles(col.series[uid].window(s, now))]
                allc += cyc
                lines.append(f"  {self.label(h)}: " + (f"{statistics.fmean(cyc) / L_PER_GAL:.2f} gal/cycle ({len(cyc)} cycles)" if cyc else "no cycles"))
            lines.append("  Combined: " + (f"{statistics.fmean(allc) / L_PER_GAL:.2f} gal/cycle ({len(allc)} cycles)" if allc else "no cycles"))
            lines.append(f"  Sources: {self._prov(col, self.houses, s, now)}")
        return self._finish(lines, col)

    # ---------- Query 3: electricity comparison ----------
    def energy_kwh(self, readings):
        e = self.cfg["electricity"]
        rs = sorted(readings, key=lambda r: r.ts)
        kwh = 0.0
        for a, b in zip(rs, rs[1:]):
            dt_h = min((b.ts - a.ts).total_seconds(), e["max_gap_seconds"]) / 3600
            if e["mode"] == "amps":
                kwh += a.value * self.cfg["mains_voltage"] * dt_h / 1000
            elif e["mode"] == "watts":
                kwh += a.value * dt_h / 1000
            else:  # "kwh_interval": each reading already is kWh for its interval
                kwh += a.value
        if e["mode"] == "kwh_interval" and rs:
            kwh += rs[-1].value
        return kwh

    def q_electricity(self):
        now = self.now()
        s24, s8d = now - DAY, now - 8 * DAY
        col = self.collect("electricity", s8d, now)   # 24h answer + 7-day baseline in one fetch
        use, base = {}, {}
        for h in self.houses:
            use[h] = self.energy_kwh(col.readings(h, s24, now))
            base[h] = self.energy_kwh(col.readings(h, s8d, s24)) / 7
        lines = ["Electricity consumption, past 24 hours", f"Window: {self.pst(s24)} -> {self.pst(now)}", ""]
        for h in self.houses:
            devs = ", ".join(f"{self.devices[u].name} [{'local' if not self.devices[u].shared else 'shared'}]"
                             for u in col.by_house[h])
            lines.append(f"  {self.label(h)}: {use[h]:.2f} kWh   (devices: {devs or 'none'}; "
                         f"sources: {self._prov(col, [h], s24, now)})")
        a, b = self.houses
        hi, lo = (a, b) if use[a] >= use[b] else (b, a)
        diff = use[hi] - use[lo]
        pct = diff / use[lo] * 100 if use[lo] else float("inf")
        lines += ["", f"{self.label(hi)} consumed more electricity, by {diff:.2f} kWh ({pct:.1f}% more than {self.label(lo)})."]
        ratio = self.cfg["electricity"]["anomaly_ratio"]
        for h in self.houses:
            if base[h] > 0 and use[h] > ratio * base[h]:
                lines.append(f"Note: {self.label(h)} used {use[h] / base[h]:.2f}x its prior 7-day daily average "
                             f"({base[h]:.2f} kWh/day) - unusually high.")
        lines.append(f"Assumption: kWh = sum(I x {self.cfg['mains_voltage']} V x dt) / 1000, dt capped at "
                     f"{self.cfg['electricity']['max_gap_seconds']} s.")
        return self._finish(lines, col)

    def _finish(self, lines, col):
        lines += ["", "Distributed retrieval plan:"] + [f"  - {n}" for n in col.notes]
        if not col.complete:
            lines.append("  WARNING: result is based on incomplete data.")
        return "\n".join(lines)

    def run(self, qid):
        return {1: self.q_moisture, 2: self.q_water, 3: self.q_electricity}[qid]()
