# Query shapes

`shapes.sql` has 85 queries of one operator each, as analysts and dbt models write them: groupings by truncated dates, sessions with `lag`, first and last values, top rows per key, pivots, quantiles, text, JSON, lists, `ASOF` and range joins, `ROLLUP`, decimals, casts, window frames.

`shop.sql` has 119 more over a made-up web shop: funnels, retention, sessions, deduplication with `QUALIFY`, gaps and islands, running distinct counts, pivots, `UNNEST` with joins, JSON with groupings, offers by range joins, running totals and returning customers by self joins, attribution, experiments. Run it with `--queries shop.sql`.

`reports.sql` has 101 over the same web shop, as reports and dashboards ask them: concatenated and hashed keys, struct and JSON results, statistics, unions of sources, returns on logarithms, columns made by `CASE`. Run it with `--queries reports.sql`.

`shapes.py BIN [--queries FILE] [--rows N] [--workers N] [--runs N] [--only TEXT] [--compression NAME]` times them against DuckDB on the same Parquet files, warm, and ranks them by how many times as long iceblood takes. It also compares the results. `any_value` may differ, as any row is right. With 10 million rows it takes 5 minutes for 4 workers and 8 for 1. The files go to `$SHAPES_DATA`, or to a folder for temporary files.
