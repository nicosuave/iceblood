# Inequality joins against DuckDB

Scripts behind [docs/research/joins.md](../../docs/research/joins.md). `../requirements.txt` has what to install; `BIN` is an iceblood binary.

- `check.py BIN [DIR]`: answers and row groups scanned for 29 shapes of joins that bound a large table by a tiny one, such as
  `s.day >= t.x AND s.day < t.y`. Fails when an answer differs. Makes its tables on the first run.
- `speed.py BIN [RANGES..]`: point-in-range and overlap joins as the small side grows, on local files.
