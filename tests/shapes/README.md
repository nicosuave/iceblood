# Query shapes

`shapes.sql` has 85 queries of one operator each, as analysts and dbt models write them: groupings by truncated dates, sessions with `lag`, first and last values, top rows per key, pivots, quantiles, text, JSON, lists, `ASOF` and range joins, `ROLLUP`, decimals, casts, window frames.

`shapes.py BIN [--rows N] [--workers N] [--runs N] [--only TEXT]` times them against DuckDB on the same Parquet files, warm, and ranks them by how many times as long iceblood takes. It also compares the results. `any_value` may differ, as any row is right. With 10 million rows it takes 5 minutes for 4 workers and 8 for 1. The files go to `$SHAPES_DATA`, or to a folder for temporary files.
