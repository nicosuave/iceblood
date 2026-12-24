# Checks behind the Parquet decoding research

What [docs/research/parquet-decoding.md](../../docs/research/parquet-decoding.md) measured. The scripts need Python with `duckdb`, `pyarrow` and `numpy`; `row_groups.py` also needs DuckDB's `tpch` extension and a build of `apps/s3sim`. Run them on an idle machine.

| File | What it does |
|---|---|
| `make.py DIR` | Writes one file of 8 M rows per encoding and codec |
| `decode.py DIR BINARY... [-- CASE...]` | Decode time per row, for one or more builds and DuckDB, at four selectivities; compares answers |
| `nested.py FILE BINARY` | The same for lists and structs |
| `row_groups.py BINARY S3SIM DIR [LATENCY_US CONN_MBPS TOTAL_MBPS]` | One table with four row group sizes, read from the simulated S3 server |
| `alp.py BINARY` | Reads `alp.parquet` and compares the ALP column with its plain copy |
| `alp.parquet` | 2,000 rows written by parquet-rs 60.2.0: `i` plain, `d` ALP (encoding 10), `e` plain with the same values as `d`, every 500th a NaN |
| `split-and-lengths.patch` | Trial, not finished work, against 21cea96: `BYTE_STREAM_SPLIT` as an 8x8 byte transpose, and `DELTA_LENGTH_BYTE_ARRAY` read without a rewrite to plain values |
