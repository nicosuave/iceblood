# Page cache

`repeat.py` runs each query several times in one server and compares every answer with the first, so what
comes from the cache of decompressed pages is compared with what was read. It needs `pyarrow`.

```sh
python3 tests/page-cache/repeat.py ./iceblood WAREHOUSE DIRECTORY_OF_SQL_FILES
python3 tests/page-cache/repeat.py ./iceblood WAREHOUSE DIRECTORY_OF_SQL_FILES --cache-memory 1
```

The second keeps so little that pages come and go all the time. On a store that takes AWS's settings from the
environment, the times that it prints show what repeating a query saves.

`kept_deltas.py` writes files of delta-encoded integers, whose pages the cache keeps as plain values, and compares four runs of
random filters and sums with DuckDB. It needs `duckdb` too, and no warehouse.

```sh
python3 tests/page-cache/kept_deltas.py ./iceblood 1 60
```
