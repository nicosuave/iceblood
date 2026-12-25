# DuckDB 2.1 alpha

DuckDB v2.1.0-alpha62493 (`168f583e39`, 2026-12-21) against DuckDB 2.0.1 and iceblood 8aa44f54. The alpha's Iceberg extension (`4c0c0874c4`) crashes with a segmentation fault on every
`iceberg_scan`, so DuckDB scans the tables' Parquet files here. iceblood scans the Iceberg tables. Setup and measurement: [DuckDB scan configurations](conditions.md#methodology).

## Simulated S3

Geometric mean speedup of the first over the second, and the number of queries on which the first is slower. 20 ms TTFB, 100 MB/s per connection, 600 MB/s aggregate:

Versions: iceblood 8aa44f54, DuckDB 2.0.1 and 2.1.0-alpha62493 · [Methodology](methodology.md#duckdb-on-parquet-files)

| Comparison | TPC-H SF10 | TPC-DS SF10 | TPC-DS SF1 |
|---|---:|---:|---:|
| iceblood vs. 2.1 alpha | 1.39x (0) | 1.83x (2) | 1.44x (2) |
| iceblood vs. 2.0.1 | 1.20x (3) | 1.53x (1) | 1.49x (1) |
| iceblood vs. 2.1 alpha, metadata cache | 1.30x (3) | 1.54x (10) | **0.83x (81)** |
| iceblood vs. 2.0.1, metadata cache | 1.13x (8) | 1.28x (18) | **0.87x (73)** |
| iceblood, warm metadata vs. 2.1 alpha, metadata cache | 1.44x (1) | 1.89x (3) | 1.38x (11) |
| iceblood, warm metadata vs. 2.0.1, metadata cache | 1.25x (2) | 1.56x (1) | 1.45x (6) |
| 2.1 alpha vs. 2.0.1 | **0.87x (15)** | **0.84x (76)** | 1.04x (30) |
| 2.1 alpha vs. 2.0.1, metadata cache | **0.87x (15)** | **0.83x (73)** | 1.05x (37) |

Requests / GB transferred, metadata cache in DuckDB:

Versions: iceblood 8aa44f54, DuckDB 2.0.1 and 2.1.0-alpha62493 · [Methodology](methodology.md#duckdb-on-parquet-files)

| Engine | TPC-H SF10 | TPC-DS SF10 | TPC-DS SF1 |
|---|---:|---:|---:|
| iceblood | 5,681 / 8.3 | 17,126 / 13.7 | 5,398 / 1.6 |
| DuckDB 2.1 alpha | 7,826 / 13.0 | 21,397 / 31.7 | 2,863 / 1.6 |
| DuckDB 2.0.1 | 6,373 / 8.4 | 16,151 / 13.7 | 2,843 / 1.6 |

- **The alpha transfers more data than 2.0.1**, which offsets its execution gains: TPC-H Q4 (244 to 883 MB), Q12 (335 to 973 MB), Q21 (364 to 958 MB), Q18 (216 to 540 MB), Q10 (435 to 858 MB), Q3 (439 to 853 MB), Q19 (535 to 953 MB), Q5 (493 to 764 MB). The cause isn't known.

## Local Parquet

Execution without network: both versions on local files in the page cache, 3 threads on 3 cores, metadata cached, lower of two runs. The alpha is 1.06x faster on TPC-H SF10 and 1.21x on
TPC-DS SF10 (geometric means), with identical results.

- **TPC-H, at least 1.2x faster**: Q21 (1.85x), Q22 (1.55x), Q9 (1.47x), Q13 (1.21x), Q16 (1.20x).
- **TPC-DS, at least 1.2x faster**: Q22 (6.26x), Q2 (2.63x), Q59 (2.38x), Q14 (1.71x), Q15 (1.67x), Q24 (1.63x), Q39 (1.61x), Q41 (1.60x), Q74 (1.59x), Q93 (1.48x), Q95 (1.48x), Q64 (1.47x), Q78 (1.46x), Q13 (1.45x), Q30 (1.45x), Q81 (1.44x), Q35 (1.43x), Q17 (1.41x), Q43 (1.39x), Q72 (1.39x), Q28 (1.37x), Q50 (1.36x), Q9 (1.35x), Q38 (1.35x), Q40 (1.34x), Q23 (1.33x), Q69 (1.33x), Q62 (1.30x), Q87 (1.30x), Q47 (1.29x), Q11 (1.28x), Q86 (1.28x), Q6 (1.25x), Q25 (1.25x), Q57 (1.23x), Q80 (1.23x), Q99 (1.22x), Q1 (1.21x).
- **At most 0.85x**: TPC-H Q5 (0.82x), Q17 (0.46x); TPC-DS Q55 (0.81x).

Causes, from the plans of both versions and DuckDB's merged pull requests:

| Change | Pull request | Queries |
|---|---|---|
| Partial aggregation below joins for `ROLLUP`, `CUBE` and `GROUPING SETS`, on exported aggregate states | duckdb/duckdb#28790 | TPC-DS Q22 |
| `sum(CASE WHEN c THEN x END)` rewritten to `sum(x) FILTER (WHERE c)`: states are updated only for matching rows | duckdb/duckdb#28799 | TPC-DS Q2, Q59; Q43, Q50, Q62, Q72, Q99 |
| `TOP_KEY_FILTER`: bounds the input of `GROUP BY k ORDER BY k LIMIT n`, and pushes the bound into scans | duckdb/duckdb#28809 | TPC-DS Q15, Q17, Q35, Q41, Q43, Q50, Q62, Q69, Q99 |
| `DISTINCT` removed over distinct input; `INTERSECT` and `EXCEPT` planned as joins | duckdb/duckdb#28792, duckdb/duckdb#28002 | TPC-DS Q14, Q38, Q87 |
| Runtime filters for `RIGHT ANTI` joins, which build on the small side | duckdb/duckdb#28791 | TPC-H Q21 |
| `MARK` joins simplified to `SEMI` and `ANTI` joins | duckdb/duckdb#28732 | TPC-H Q16, Q22; TPC-DS Q35 |
| Correlated subqueries decorrelated without a distinct key domain | duckdb/duckdb#29733 | TPC-DS Q1. TPC-H Q17 is slower: the subquery aggregates every part |

The attribution is by plan shape; the changes were not measured in isolation. TPC-H Q9, Q13 and TPC-DS Q93 have the same plan in both versions.

Reproduction: `conditions.py --other-duckdb` and `duckdb_versions.py` in [tests/benchmark](../../tests/benchmark/README.md). `iceberg` is not loaded in the alpha.
