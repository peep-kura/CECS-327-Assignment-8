"""Distributed query engine over a partially replicated two-house system."""
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .timeseries import Reading, TimeSeries, num, to_utc

L_PER_GAL = 3.78541
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
WINDOWS = [("past hour", HOUR), ("past week", 7 * DAY), ("past month", 30 * DAY)]


class Collected:
    """Per-sensor series for one kind of sensor, plus the retrieval plan."""

    def __init__(self):
        self.series = {}                  # sensor uid -> TimeSeries
        self.sensors = {}                 # sensor uid -> Sensor
        self.by_house = defaultdict(list)  # house -> [sensor uid]
        self.notes = []
        self.complete = True

    def readings(self, house, start, end):
        return [r for uid in self.by_house[house] for r in self.series[uid].window(start, end)]


class Engine:
    def __init__(self, cfg, sources, sensors, sharing_start, now_fn=None):
        self.cfg, self.sources, self.sensors = cfg, sources, sensors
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
    def _convert(self, kind, s, raw):
        if kind == "moisture" and self.cfg["moisture"]["mode"] == "percent_of_range" and s.vmax > s.vmin:
            return (raw - s.vmin) / (s.vmax - s.vmin) * 100
        return raw

    def _fetch(self, kind, src, sens, start, end, tag):
        """Read board rows from one database and split them into per-sensor readings."""
        by_board = defaultdict(list)
        for s in sens:
            by_board[s.board_uid].append(s)
        per = defaultdict(list)
        for board, ts, payload in src.fetch_readings(list(by_board), start, end):
            for s in by_board.get(board, []):
                raw = num(payload.get(s.name))
                if raw is not None:
                    per[s.uid].append(Reading(to_utc(ts), self._convert(kind, s, raw), tag))
        return per

    def collect(self, kind, start, end):
        """Gather `kind` readings for [start, end) from the right database(s)."""
        out, t_share = Collected(), self.sharing_start
        for house in self.houses:
            sens = [s for s in self.sensors.values() if s.kind == kind and s.house == house]
            if not sens:
                out.notes.append(f"{self.label(house)}: no '{kind}' sensors found in metadata")
                continue
            for s in sens:
                out.sensors[s.uid] = s
                out.by_house[house].append(s.uid)
            parts = []  # owner's original data first so it wins on duplicate timestamps
            if house == self.local:
                parts.append(self._fetch(kind, self.sources[house], sens, start, end, "local-own"))
                out.notes.append(f"{self.label(house)} (local, owner): read from local database - complete")
            else:
                replica_from = max(start, t_share)
                if start < t_share:
                    gap_end = min(end, t_share)
                    try:
                        parts.append(self._fetch(kind, self.sources[house], sens, start, gap_end, "peer-original"))
                        out.notes.append(
                            f"{self.label(house)} (peer): window starts {self.pst(start)}, before sharing began "
                            f"({self.pst(t_share)}) -> fetched gap up to {self.pst(gap_end)} from {self.label(house)}'s original DB")
                    except Exception as exc:  # peer unreachable -> answer is partial, say so
                        out.complete = False
                        out.notes.append(f"{self.label(house)} (peer): ORIGINAL DB UNREACHABLE ({exc}); "
                                         f"pre-sharing data missing, result is PARTIAL")
                else:
                    out.notes.append(f"{self.label(house)} (peer): window fully after sharing start "
                                     f"({self.pst(t_share)}) -> local replica is complete")
                if replica_from < end:
                    parts.append(self._fetch(kind, self.sources[self.local], sens, replica_from, end, "local-replica"))
            for part in parts:
                for uid, rows in part.items():
                    out.series.setdefault(uid, TimeSeries()).add(rows)
        for h in self.houses:                      # drop sensors with no rows at all
            out.by_house[h] = [u for u in out.by_house[h] if u in out.series]
        return out

    @staticmethod
    def _prov(col, houses, start, end):
        c = Counter(r.src for h in houses for r in col.readings(h, start, end))
        return ", ".join(f"{k}={v}" for k, v in sorted(c.items())) or "no rows"

    # ---------- Query 1: fridge moisture ----------
    def q_moisture(self):
        now = self.now()
        col = self.collect("moisture", now - 30 * DAY, now)
        unit = "% of sensor range" if self.cfg["moisture"]["mode"] == "percent_of_range" else "raw units"
        lines = [f"Average fridge moisture ({unit})", f"As of {self.pst(now)}", ""]
        for label, delta in WINDOWS:
            s = now - delta
            lines.append(f"{label.title()}:")
            allv = []
            for h in self.houses:
                vals = [r.value for r in col.readings(h, s, now)]
                allv += vals
                lines.append(f"  {self.label(h)}: " + (f"{statistics.fmean(vals):.2f} ({len(vals)} readings)" if vals else "no data"))
            lines.append("  Combined: " + (f"{statistics.fmean(allv):.2f}" if allv else "no data"))
            lines.append(f"  Sources: {self._prov(col, self.houses, s, now)}")
        return self._finish(lines, col)

    # ---------- Query 2: water per dishwasher cycle ----------
    def cycles(self, readings):
        w = self.cfg["water"]
        rs = sorted(readings, key=lambda r: r.ts)
        if w["mode"] == "reading_is_cycle":
            return [r.value for r in rs if r.value > w["cycle_threshold"]]
        gap = timedelta(minutes=w["cycle_gap_minutes"])
        out, cur, last = [], 0.0, None
        for r in rs:
            if r.value <= w["cycle_threshold"]:
                continue
            if last is not None and r.ts - last > gap:
                out.append(cur)
                cur = 0.0
            cur += r.value
            last = r.ts
        if last is not None:
            out.append(cur)
        return out

    def q_water(self):
        now = self.now()
        col = self.collect("water", now - 30 * DAY, now)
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
        return kwh

    def house_energy(self, col, house, start, end):
        return sum(self.energy_kwh(col.series[u].window(start, end)) for u in col.by_house[house])

    def q_electricity(self):
        now = self.now()
        s24, s8d = now - DAY, now - 8 * DAY
        col = self.collect("electricity", s8d, now)   # 24h answer + 7-day baseline in one fetch
        use = {h: self.house_energy(col, h, s24, now) for h in self.houses}
        base = {h: self.house_energy(col, h, s8d, s24) / 7 for h in self.houses}
        lines = ["Electricity consumption, past 24 hours", f"Window: {self.pst(s24)} -> {self.pst(now)}", ""]
        for h in self.houses:
            names = sorted({f"{col.sensors[u].device_name} [{'shared' if col.sensors[u].shared else 'local'}]"
                            for u in col.by_house[h]})
            lines.append(f"  {self.label(h)}: {use[h]:.2f} kWh   (ammeters on: {', '.join(names) or 'none'}; "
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
        lines.append(f"Assumption: kWh = sum(I x {self.cfg['mains_voltage']} V x dt) / 1000 over every ammeter in the house, "
                     f"dt capped at {self.cfg['electricity']['max_gap_seconds']} s.")
        return self._finish(lines, col)

    def _finish(self, lines, col):
        lines += ["", "Distributed retrieval plan:"] + [f"  - {n}" for n in col.notes]
        if not col.complete:
            lines.append("  WARNING: result is based on incomplete data.")
        return "\n".join(lines)

    def run(self, qid):
        return {1: self.q_moisture, 2: self.q_water, 3: self.q_electricity}[qid]()