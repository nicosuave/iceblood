# Conformance

iceblood against the Iceberg specification and other engines, and against files, tables and expected answers that others wrote: [apache/parquet-testing](https://github.com/apache/parquet-testing) and the test suites of the Iceberg projects.
`corpora.py` has the commit that each is pinned to and fetches it once into `$ICEBLOOD_TESTS/conformance` (`/tmp/iceblood-tests/conformance` by default). Nothing of theirs is in this repository.

```sh
python3 tests/conformance/parquet_files.py ./iceblood
python3 tests/conformance/brotli_pages.py ./iceblood
python3 tests/conformance/variants.py ./iceblood
python3 tests/conformance/duckdb_iceberg.py ./iceblood
python3 tests/conformance/metadata_files.py ./iceblood
python3 tests/conformance/verification.py ./iceblood
python3 tests/conformance/vectors.py ./iceblood
python3 tests/conformance/crafted.py ./iceblood
python3 tests/conformance/names.py ./iceblood
python3 tests/conformance/stored_types.py ./iceblood
python3 tests/conformance/versions.py ./iceblood-old ./iceblood
python3 tests/conformance/constrained.py ./iceblood
python3 tests/conformance/writes.py ./iceblood
python3 tests/conformance/foreign.py ./iceblood
python3 tests/conformance/mixed.py ./iceblood 1 40
python3 tests/conformance/declared.py ./iceblood
python3 tests/conformance/evolved.py ./iceblood
```

| Script | What it checks |
|---|---|
| `parquet_files.py` | Every Parquet file of parquet-testing, valid and damaged: the rows are DuckDB's, or pyarrow's count where DuckDB can't read the file. Files with features that iceblood lacks are listed in `UNSUPPORTED` and counted apart |
| `brotli_pages.py` | Random files with Brotli pages of every level, written by Arrow: the rows are those of the same file without compression, in iceblood and in DuckDB |
| `variants.py` | Its variants: plain, shredded and damaged. The expected values are decoded by `variant_bytes.py`, a second reader of the binary format |
| `duckdb_iceberg.py` | The queries of duckdb-iceberg's own tests over the tables it ships, with the answers written there. Tests that damage a table on purpose are prepared by DuckDB, and the tables are then read by iceblood |
| `metadata_files.py` | The table metadata that Iceberg's Java, Rust and Go test their readers with, valid and damaged, and valid files without each of their members |
| `verification.py` | The reference tables of [apache/iceberg-verification](https://github.com/apache/iceberg-verification), opened from their metadata files and read at every snapshot, against the rows its `expected/scan.json` derives from the specification: appends, nested and primitive types, v1 and v2 partitions, position deletes, deletion vectors, initial defaults and row lineage. Rows go through Parquet so that values keep their types, and are compared by field ID. Fields iceblood can't read yet are in `UNREAD`, and tables not compared yet in `SKIPPED` |
| `vectors.py` | Their deletion vectors, put in the place of the one of a table, whole and damaged |
| `crafted.py` | Tables that the specification allows and no writer at hand makes: partition columns promoted, unknown transforms, position deletes with rows, projection of missing columns, files in another order than they claim, false counts, sizes, formats, offsets and summaries, ids that name nothing, equality deletes on reals, equality deletes of a spec with only void fields, truncation at the least number, bounds of geometries |
| `names.py` | How columns are found in files: by field ID, by name mapping, or by name. 200 random tables with names that are easily confused (`a.b` beside a struct `a` with a field `b`), whose files lose their IDs and get other names, orders and columns; then renames, drops and adds with more rows. DuckDB has the same rows. Arguments: first seed, number of tables |
| `stored_types.py` | Data files that store a column as another type than the table has: 24 stored types under 18 table types, as a column and in a struct. iceblood has DuckDB's value or an error, never another value. Groups, lists, repeated field IDs and numbers out of range are errors, by field ID and by name mapping |
| `constrained.py` | Four tables with keys and checks declared by ADD CONSTRAINT, ADD PRIMARY KEY and CREATE UNIQUE INDEX in a REST catalog: read by all engines after each step, across the snapshots that declare something, and changed, compacted, rolled back and expired by Spark and Trino. |
| `versions.py` | Two versions of iceblood on the same tables and views: each reads and changes what the other made, 15 kinds of them. What the older version lacks is printed, not judged. |
| `writes.py` | 29 tables that iceblood writes: types, partition transforms, `INSERT`, `DELETE`, `UPDATE`, `MERGE`, compaction, evolution, tags, branches and upgrades. After each statement Spark, Trino, PyIceberg, DuckDB and iceblood read the table, and `spec.py` checks its files |
| `foreign.py` | 67 tables that Spark, Trino, PyIceberg and Flink write, in Parquet, ORC and Avro, read by iceblood, then changed by it and read by all |
| `mixed.py` | 16 tables that iceblood, Spark, Trino, PyIceberg and Flink change in random turns: `INSERT` (also with `ORDER BY`), `INSERT OVERWRITE`, `DELETE`, `UPDATE`, `MERGE`, transactions, Bloom filter indexes, columns, defaults, partitions, compaction, expiry, rollback, branches and upgrades. All read the table after each step, and iceblood and Spark read old snapshots again. A seed, a number of steps and names pick a run |
| `declared.py` | Tables with columns of types that Iceberg lacks (`INTERVAL`, `HUGEINT`, `ENUM`, `UNION`, ..), changed by Spark, Trino, PyIceberg and Flink. iceblood reads the declared values and the others the stored ones after each step, `ALTER COLUMN TYPE` turns columns into these types and back between their changes, values that aren't of the type are errors, and members of a union that another engine drops, adds or moves never pass for others |
| `evolved.py` | Changes of the schema that rows, defaults or old partition specs depend on, in 2 minutes: columns widened that an old spec has, defaults widened with their column, fields with defaults in structs, also in lists and maps. After each step the readers of `writes.py` read the table |

`writes.py`, `foreign.py`, `mixed.py`, `declared.py` and `evolved.py` use Iceberg's REST catalog (`../spark/lab.py`), and DuckDB holds the expected rows. Without more arguments they run in up to four processes with 5 GB of memory each and take an hour or more;
names or parts of them pick tables (`foreign.py ./iceblood flink_plain`). They fetch Spark, Trino and Flink once and need `pip install duckdb pyarrow pyiceberg fastavro backports.zstd pyspark`.
`history.py` checks each metadata file against the one before: ids that aren't used twice, promotions, defaults, sequence numbers, row ids and logs. `spec.py` checks metadata, manifest lists, manifests, Avro and Parquet field ids, bounds, counts, partition values, deletion vectors and row ids of a table, each under the name of the requirement. [SPEC.md](SPEC.md) lists the requirements of the specification, the test of each, and those without one.
What a reader can't do (`can't`) is counted apart from what it gets right. `data.py` has the columns, rows, filters and orders, `tables.py` a table and its twin, `trino.py` and `flink.py` start those.

Each ends with totals and exits with 1 if anything is wrong. `duckdb_iceberg.py` still does: what remains is listed by name, some of it metadata that DuckDB refuses and Iceberg Java or iceblood
reads (`ANSWERED, should be refused`).
