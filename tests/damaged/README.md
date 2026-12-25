# Damaged files

`damaged.py` changes a few bytes of real files and reads them: Parquet, CSV and JSON by path, ORC and Avro as the data file of an Iceberg
table, and whole Iceberg tables with one of their files changed, metadata and manifests included. A damaged file has to be an error, or
to give the rows of the sound one. Where it gives others, DuckDB and Arrow (fastavro for Avro) read it too, as many changes make another
sound file: a digit in a CSV file, or a value in a page without a checksum. iceblood runs with `--verify-files`.

```sh
python3 tests/damaged/damaged.py ./iceblood parquet parquet-testing/data/*.parquet --rounds 20 --seed 1
```

Each round changes every file once, by a bit, a byte, zeros, bytes left out, or bytes copied to another place; half of the changes are near
an end, where headers and footers are. The same seed makes the same changes. It needs `duckdb` on the path, pyarrow and fastavro.

| Outcome | |
|---|---|
| `error` | The file was refused |
| `same` | The rows of the sound file, in any order |
| `as DuckDB` | Other rows, and DuckDB has the same ones |
| `as others` | DuckDB refuses the file, but Arrow or fastavro reads it, or DuckDB read the sound one differently already |
| `odd values` | Others refuse a value that iceblood passes on: a decimal of more than 18 digits or in an ORC file, or text or a decimal in a place that `--verify-files` doesn't look at |
| `unlike DuckDB` | DuckDB has other rows. Listed, to look at: for CSV, mostly another guess at the dialect |
| `nobody to ask` | DuckDB couldn't read the sound table either |
| `alone` | All others refuse the file. **A failure** |
| `CRASH` | A trap, a signal, or no answer within a minute. **A failure** |

ORC files have no checksums. A wrong length of a run of numbers is noticed at the end of a stream, not at the end of each page, so a few
ORC files may still be `alone`.

Files of failures and of `unlike DuckDB` stay in `--keep DIR`. Sound files to start from:

- **Parquet:** `data` of [parquet-testing](https://github.com/apache/parquet-testing), which `tests/conformance` fetches
- **ORC:** `examples` of [apache/orc](https://github.com/apache/orc)
- **Avro:** `share/test/data` of [apache/avro](https://github.com/apache/avro)
- **CSV, JSON:** `data/csv` and `data/json` of [DuckDB](https://github.com/duckdb/duckdb)
- **Tables:** `data/persistent` of [duckdb-iceberg](https://github.com/duckdb/duckdb-iceberg), run from the folder above `data`, since their
  metadata has relative paths
