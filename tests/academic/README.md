# Checks behind the academic research

What [docs/research/academic.md](../../docs/research/academic.md) measured, in the order to run it. The scripts need Python with `pyarrow`, `pyiceberg[sql-sqlite]` and `duckdb`. A warehouse is a directory with one Iceberg table a directory; the runs used TPC-H and TPC-DS at scale factor 10.

| Script | What it does |
|---|---|
| `rewrite_encodings.py SOURCE TARGET MODE TABLE...` | Rewrites tables with an encoding and codec chosen per column |
| `s3_lake.py ROOT WAREHOUSE...` | Lays warehouses out as buckets for the simulated S3 server, `s3sim` |
| `early_totals.py TPCDS_QUERIES TARGET` | Writes pairs of queries, with and without totals made before the join |
| `compare.py QUERIES ROUNDS REPEAT BINARY=WAREHOUSE...` | Times builds or warehouses against each other, compares their answers and counts bytes |
| `footer_distinct.py WAREHOUSE TABLE...` | Compares distinct counts worked out from Parquet footers with true ones |
| `choke_points.py ICEBLOOD FOLDER` | Times TPC-H queries with the date range that a join implies written out, for [tpch-choke-points.md](../../docs/research/tpch-choke-points.md) |

`grow-groups.patch` is a trial, not finished work: it lets a worker's grouping table grow while it runs. `remember-filters.patch` is another: it keeps which rows passed a filter for the next scan. Both apply to 597b489.
