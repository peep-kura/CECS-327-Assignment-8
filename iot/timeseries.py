"""Time-series container: sorted list + binary search + heap merge."""
import bisect
import heapq
import re
from dataclasses import dataclass
from datetime import datetime, timezone

META_KEYS = {"asset_uid", "parent_asset_uid", "board_name", "timestamp", "time", "topic", "unit", "asset_name"}


@dataclass(frozen=True)
class Reading:
    ts: datetime      # always timezone-aware UTC
    value: float
    src: str          # provenance: local-own | local-replica | peer-original


def to_utc(ts) -> datetime:
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def extract_value(payload: dict, key_regex=None):
    """Pull the numeric sensor value out of a DataNiz JSON payload."""
    items = [(k, v) for k, v in payload.items() if k.lower() not in META_KEYS]
    if key_regex:
        pat = re.compile(key_regex, re.I)
        for k, v in items:
            if pat.search(k) and _num(v) is not None:
                return _num(v)
    for _, v in items:
        if _num(v) is not None:
            return _num(v)
    return None


class TimeSeries:
    """Readings kept sorted by timestamp, de-duplicated by timestamp.

    add() merges a new sorted batch with heapq.merge (O(n+m)); window() uses
    bisect (O(log n)), so a single fetch serves hour/week/month slices.
    The first reading seen for a timestamp wins, so add the owner's
    original data before any replica data.
    """

    def __init__(self):
        self._rows = []
        self._keys = []

    def add(self, readings):
        new = sorted(readings, key=lambda r: r.ts)
        merged, last = [], None
        for r in heapq.merge(self._rows, new, key=lambda r: r.ts):
            if last is not None and r.ts == last:
                continue
            merged.append(r)
            last = r.ts
        self._rows = merged
        self._keys = [r.ts for r in merged]

    def window(self, start, end):
        lo = bisect.bisect_left(self._keys, start)
        hi = bisect.bisect_left(self._keys, end)
        return self._rows[lo:hi]

    def __len__(self):
        return len(self._rows)
