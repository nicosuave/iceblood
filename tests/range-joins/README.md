# Inequality joins against DuckDB

Scripts behind [docs/research/joins.md](../../docs/research/joins.md). `../requirements.txt` has what to install; `BIN` is an iceblood binary.

- `check.py BIN [DIR]`: answers and row groups scanned for 35 shapes of joins that bound a large table by a tiny one, such as
  `s.day >= t.x AND s.day < t.y`. Fails when an answer differs. Makes its tables on the first run.
- `intervals.py BIN [N]`: time, bytes and row groups with the join's keys as several intervals and with `--without key-runs`, also
  where one interval says as much. Run check.py first, whose tables it reads.
- `speed.py BIN [RANGES..]`: point-in-range and overlap joins as the small side grows, on local files.
- `wide_limits.py BIN SEED N [SHARE]`: random joins whose range limits, `OR` branches and keys pass 64 bits, alone and in `UNION ALL`, written by
  `CREATE TABLE AS` or `COPY` or read, against DuckDB. A share of them (default 0.7) spills under `--memory` and has one to three such values
  among up to 300,000 rows, as in #2054, where a run that met
  one started over and dropped the rows that others had written.
