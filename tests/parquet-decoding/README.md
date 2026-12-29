# Checks behind the Parquet decoding research

What [docs/research/parquet-decoding.md](../../docs/research/parquet-decoding.md) measured. The scripts need Python with `duckdb`, `pyarrow` and `numpy`; `row_groups.py` also needs DuckDB's `tpch` extension and a build of `apps/s3sim`. Run them on an idle machine.

| File | What it does |
|---|---|
| `make.py DIR` | Writes one file of 8 M rows per encoding and codec |
| `decode.py DIR BINARY... [-- CASE...]` | Decode time per row, for one or more builds and DuckDB, at four selectivities; compares answers |
| `filters.py LINEITEM.parquet BINARY... [-- WORD...]` | Filters and sums over TPC-H lineitem on one worker, for one or more builds and Quixote; compares answers with DuckDB |
| `snappy.py BINARY...` | Time per row of Snappy strings and numbers on one worker, for one or more builds and DuckDB; makes its own file and compares answers |
| `short_decimals.py BINARY... [rows=N]` | Warm sums over big-endian decimals of up to 8 bytes in PyArrow's files, data pages V1 and V2, beside DuckDB's files with the same values; compares answers |
| `nested.py FILE BINARY` | The same for lists and structs |
| `lists.py BINARY` | Strings in lists as `DELTA_LENGTH_BYTE_ARRAY`, in several page sizes and versions: answers against DuckDB |
| `row_groups.py BINARY S3SIM DIR [LATENCY_US CONN_MBPS TOTAL_MBPS]` | One table with four row group sizes, read from the simulated S3 server |
| `alp.py BINARY` | Reads `alp.parquet` and compares the ALP column with its plain copy |
| `wide_footers.py DIR BINARY...` | Cold queries on an Iceberg table of 8 files with 301 columns and 200 row groups each, where footers are most of the work, for one or more builds; compares answers (also needs `pyiceberg`) |
| `alp.parquet` | 2,000 rows written by parquet-rs 60.2.0: `i` plain, `d` ALP (encoding 10), `e` plain with the same values as `d`, every 500th a NaN |
