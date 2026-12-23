# Which queries skip files

```sh
python tests/file-skipping/compare.py ./iceblood [--rows N] [--only queries|partitions]
```

- **`queries`** asks iceblood and DuckDB the 73 questions in `queries.sql` of one Iceberg table: 20 files with a range of `x`
  and a day of `ts` each, and columns that hardly compress. It prints files opened, MB read and milliseconds for both, and
  compares the answers. This is what [the review of DuckDB Iceberg](../../docs/research/duckdb-iceberg.md) is based on. More MB
  than DuckDB is not an error.
- **`partitions`** counts rows of tables partitioned by `truncate` and `day`, with and without column statistics, written by
  PyIceberg and by iceblood. The integers include those whose partition value wraps round.

Tables are made in a temporary folder. It takes about 40 seconds and 1 GB of disk, and ends with 1 if an answer is wrong. A file
opened twice, such as by a query and its subquery, counts twice for iceblood and once for DuckDB.

```sh
python tests/file-skipping/repeat.py ./iceblood [--questions N] [--seed N]
```

Asks random questions of two small tables with many manifests, nulls, a later column and deletes, three times each in one process:
first manifests are read as they are, then in the packed form that the cache keeps. What is skipped and the answers must be the same
each time, and the same as without skipping and counting from metadata. 300 questions take about 15 seconds.
