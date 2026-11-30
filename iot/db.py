"""Database access. Every source exposes the same small interface:

    fetch_metadata()                  -> list[dict]
    fetch_readings(uids, start, end)  -> list[(uid, ts, payload_dict)]  (start <= ts < end)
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

    def fetch_metadata(self):
        from psycopg2 import extras, sql
        with closing(self._connect()) as conn, conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
            cur.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(self.meta_table)))
            return [dict(r) for r in cur.fetchall()]

    def fetch_readings(self, uids, start, end):
        from psycopg2 import sql
        if not uids or start >= end:
            return []
        t, p = self.schema["time_col"], self.schema["payload_col"]
        query = sql.SQL(
            "SELECT {t}, {p} FROM {tbl} WHERE {t} >= %s AND {t} < %s AND {p}->>%s = ANY(%s) ORDER BY {t}"
        ).format(t=sql.Identifier(t), p=sql.Identifier(p), tbl=sql.Identifier(self.table))
        uid_key = self.schema["uid_key"]
        out = []
        with closing(self._connect()) as conn, conn.cursor() as cur:
            cur.execute(query, (start, end, uid_key, list(uids)))
            for ts, payload in cur.fetchall():
                if isinstance(payload, str):
                    payload = json.loads(payload)
                out.append((payload.get(uid_key), ts, payload))
        return out
