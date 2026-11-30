# CECS 327 Assignment 8 - Distributed End-to-End IoT System

Two students = two smart houses. Each has its own DataNiz account, devices and Postgres/NeonDB database.
DataNiz sharing is **forward-only**, so a local DB holds all of its owner's data but the teammate's data
only from the sharing start time (`T_share`) onward. A TCP client/server answers three fixed queries over
this partially replicated data without exporting or merging everything into one database.

```
client.py --TCP--> server.py --> Engine --+--> local DB  (own data + replicated peer data >= T_share)
                                           +--> peer DB   (ONLY the missing pre-T_share gap, on demand)
```

## Layout
| File | Purpose |
|---|---|
| `client.py` | Accepts only the 3 supported queries, rejects the rest, prints the server result |
| `server.py` | Threaded TCP server; calls the engine |
| `iot/engine.py` | Distributed query processing, completeness check, calculations, PST/imperial output |
| `iot/metadata.py` | DataNiz metadata -> device kind, owning house, local/shared |
| `iot/db.py` | Postgres access (`fetch_metadata`, `fetch_readings`) |
| `iot/timeseries.py` | Sorted list + `heapq.merge` + `bisect` + de-duplication |
| `iot/demo_source.py` | Synthetic forward-only databases for `--demo` and tests |
| `tools/discover_metadata.py` | Prints metadata/payloads to help fill `config.json` |
| `tests/test_distributed.py` | Unit tests (no DB needed) |

## Quick start (no DataNiz needed)
```bash
pip install -r requirements.txt
python -m unittest discover -s tests
python server.py --demo            # terminal 1
python client.py                   # terminal 2
```

## Real setup
1. In DataNiz create your devices (fridge moisture, dishwasher water, ammeter). Generate local-only data first,
   **then** enable sharing with your teammate. Note the time sharing was enabled.
2. Both students: `cp config.example.json config.json`; set `local_house` (`A` on House A's server, `B` on House B's),
   table names, and `sharing_start_utc` (or set it to `null` to auto-detect the first replicated peer row).
3. Export connection strings (the server needs read access to both DBs; the peer DB is only read for the gap):
   ```bash
   export HOUSE_A_DSN='postgresql://user:pass@host/db?sslmode=require'
   export HOUSE_B_DSN='postgresql://user:pass@host/db?sslmode=require'
   ```
4. `python tools/discover_metadata.py --config config.json --house A` and check the classified devices.
   If house or type is not detected, add `"device_house": {"<asset uid>": "A"}`, set a custom attribute `house`
   on the device, or adjust `device_rules` / `value_keys` / `schema` in the config.
5. Run on a Google Cloud VM (open the TCP port in the firewall): `python server.py --config config.json`,
   and on any machine `python client.py --host <VM external IP> --port 5000`.

## How it works
**Retrieval.** `PostgresSource.fetch_readings` selects `time` and `payload` where `payload->>'asset_uid'` is in the
requested device list and the time is in `[start, end)`.

**Metadata.** Metadata rows from both databases are classified by regex on name/type/custom attributes into
`fridge | dishwasher | electricity` and assigned to a house (config override > attribute `house` > name pattern).
A device is *shared* if its house is not `local_house`. Unclassified devices are ignored.

**Query completeness.** For window `[s, e)`:
- local house: read the local DB (it owns the data, so it is complete);
- peer house, `s >= T_share`: the local replica is complete;
- peer house, `s < T_share`: read the replica for `[T_share, e)` and fetch only `[s, min(e, T_share))` from the peer's
  original DB. If the peer is unreachable the answer is labelled PARTIAL.

Every answer prints a "Distributed retrieval plan" and per-window provenance (`local-own`, `local-replica`, `peer-original`).

**Calculations** (assumptions configurable in `config.json`)
- Time: handled in UTC, shown in `America/Los_Angeles` (PST/PDT).
- Windows: hour = 1 h, week = 7 d, month = 30 d.
- Moisture: mean %RH.
- Water: a cycle is a run of readings above `cycle_threshold`, ended by a gap > `cycle_gap_minutes`; litres (per-sample volume,
  or `flow_lpm` x time) are converted to gallons (/3.78541); mean across all cycles.
- Electricity: `kWh = sum(I x V x dt)/1000` with `mains_voltage` 120 V (modes `amps`, `watts`, `kwh_interval`), dt capped at
  `max_gap_seconds`. Per-house totals, winner, difference (kWh and %), and a flag if a house exceeds 1.25x its prior 7-day daily average.

## Before you submit
Check each sensor's unit in DataNiz and set `water.mode` / `electricity.mode` accordingly, run the real queries,
and copy the actual numbers into the report's bracketed placeholders. Invite the ISA to the GitHub repo.
