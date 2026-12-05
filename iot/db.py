"""Database access. Every source exposes the same small interface:

    fetch_metadata()                  -> list[dict]                 (DataNiz metadata rows)
    fetch_topics()                    -> list[(board_uid, topic)]   (topic starts with owner account)
    fetch_readings(uids, start, end)  -> list[(board_uid, ts, payload_dict)]   (start <= ts < end)
    min_time(uids)                    -> earliest timestamp stored for those boards (or None)
"""
import json
import os
from contextlib import closing


class PostgresSource:
    def __init__(self, house, house_cfg, schema):
        self.house = house
        self.dsn = os.environ.get(house_cfg["dsn_env"]) or house_cfg.get("dsn")
        if not self.dsn:
            raise RuntimeError(f"Set environment variable {house_cfg['dsn_env']} to the Postgres/NeonDB connection string")
        self.table = house_cfg["table"]
        self.meta_table = house_cfg["metadata_table"]
        self.schema = schema

    def _connect(self):
        import psycopg2
        return psycopg2.connect(self.dsn, connect_timeout=10)

    def _q(self, template, **idents):
        from psycopg2 import sql
        return sql.SQL(template).format(**{k: sql.Identifier(v) for k, v in idents.items()})

    def fetch_metadata(self):
        from psycopg2 import extras
        with closing(self._connect()) as conn, conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
            cur.execute(self._q("SELECT * FROM {m}", m=self.meta_table))
            return [dict(r) for r in cur.fetchall()]

    def fetch_topics(self):
        s = self.schema
        q = self._q("SELECT DISTINCT {p}->>%s, topic FROM {t}", p=s["payload_col"], t=self.table)
        with closing(self._connect()) as conn, conn.cursor() as cur:
            cur.execute(q, (s["uid_key"],))
            return [(u, t) for u, t in cur.fetchall() if u]

    def min_time(self, uids):
        s = self.schema
        if not uids:
            return None
        q = self._q("SELECT MIN({tc}) FROM {t} WHERE {p}->>%s = ANY(%s)", tc=s["time_col"], p=s["payload_col"], t=self.table)
        with closing(self._connect()) as conn, conn.cursor() as cur:
            cur.execute(q, (s["uid_key"], list(uids)))
            return cur.fetchone()[0]

    def fetch_readings(self, uids, start, end):
        if not uids or start >= end:
            return []
        s = self.schema
        q = self._q("SELECT {tc}, {p} FROM {t} WHERE {tc} >= %s AND {tc} < %s AND {p}->>%s = ANY(%s) ORDER BY {tc}",
                    tc=s["time_col"], p=s["payload_col"], t=self.table)
        out = []
        with closing(self._connect()) as conn, conn.cursor() as cur:
            cur.execute(q, (start, end, s["uid_key"], list(uids)))
            for ts, payload in cur.fetchall():
                if isinstance(payload, str):
                    payload = json.loads(payload)
                out.append((payload.get(s["uid_key"]), ts, payload))
        return out