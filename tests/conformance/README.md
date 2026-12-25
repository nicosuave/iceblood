# Other projects' test material

iceblood against files, tables and expected answers that others wrote: [apache/parquet-testing](https://github.com/apache/parquet-testing) and the test suites of the Iceberg projects.
`corpora.py` has the commit that each is pinned to and fetches it once into `$ICEBLOOD_TESTS/conformance` (`/tmp/iceblood-tests/conformance` by default). Nothing of theirs is in this repository.

```sh
python3 tests/conformance/parquet_files.py ./iceblood
python3 tests/conformance/variants.py ./iceblood
python3 tests/conformance/duckdb_iceberg.py ./iceblood
```

| Script | What it checks |
|---|---|
| `parquet_files.py` | Every Parquet file of parquet-testing, valid and damaged: the rows are DuckDB's, or pyarrow's count where DuckDB can't read the file. Files with features that iceblood lacks are listed in `UNSUPPORTED` and counted apart |
| `variants.py` | Its variants: plain, shredded and damaged. The expected values are decoded by `variant_bytes.py`, a second reader of the binary format |
| `duckdb_iceberg.py` | The queries of duckdb-iceberg's own tests over the tables it ships, with the answers written there. Tests that damage a table on purpose are prepared by DuckDB, and the tables are then read by iceblood |

Each ends with totals and exits with 1 if anything is wrong. `duckdb_iceberg.py` still does: what remains is listed by name, most of it damaged metadata that iceblood
reads without complaint (`ANSWERED, should be refused`).
