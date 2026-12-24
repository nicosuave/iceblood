# Hash joins beside DuckDB

`sizes.py ICEBLOOD [ROWS..]` joins 10 million rows with builds of 10 thousand to 5 million rows: dense, scattered and paired
keys, all or a tenth of the rows matching, inner, left, anti and null-safe joins.

`sides.py ICEBLOOD` prints which input is built, the peak memory and the time when a fact table joins a dimension on scattered
64-bit ids, with the fact table named first or second.

`shapes.py ICEBLOOD [NAME]` times cyclic joins, chains, self-joins, joins on either of two keys, many rows a key and payload
widths. NAME picks the shapes that contain it.

All compare the answers with DuckDB 2.0.1 on the same local Parquet files. The findings are in `docs/research/joins.md`.
