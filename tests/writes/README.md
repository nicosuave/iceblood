# Statements that change tables

- `dml_random.py ICEBLOOD SEED STEPS [--catalog] [--v2] [--turns]`: random `INSERT`, `DELETE`, `UPDATE`, `MERGE` and `TRUNCATE` over six
  tables (format versions 2 and 3; unpartitioned, by a column, by `bucket` and `truncate`), run in DuckDB too. The
  table is compared after every statement, and at the end PyIceberg and DuckDB's Iceberg extension read all six.
  350 steps take about 8 seconds. The same seed gives the same statements.
  `--catalog` puts the tables in the REST catalog that `ICEBERG_CATALOG_URI` names, and only PyIceberg reads them at
  the end. `--turns` makes each step a transaction of up to six statements, some of them rolled back, and looks for files that
  are left over. `--v2` leaves out version 3, for catalogs that can't take it.
- `views_random.py ICEBLOOD SEED STEPS`: random `CREATE OR REPLACE VIEW`, views over views, comments on views and their columns, tables replaced
  under them and `DROP SCHEMA .. CASCADE`, in the REST catalog that `ICEBERG_CATALOG_URI` names, against DuckDB.
- `incremental.py ICEBLOOD [SEED [ROUNDS]]`: random Iceberg materialized views of every incremental strategy (`merge`, `recompute`, `merge, recompute`, `rows`, and full fallback) over v2 CoW, v2 MoR with equality deletes, and v3 tables with edge values (NULLs, duplicates, NaN, -0.0, infinities, decimals, collations, intervals, timestamps, nested types), multi-refresh chains, compaction, partition evolution, rollback, expiry, renames, type promotion, `REFRESH ... INCREMENTAL`, killed refreshes, and concurrent refreshes + writer, compared with the live query (names, `typeof()`, exact multiset) and DuckDB 2.0.1.
- `incremental_queries.py ICEBLOOD SEED N`: generates random materialized view definitions (joins, outer joins, unions, subqueries, `UNNEST`, CTE joins, `DISTINCT`, aggregates, `ROLLUP`, windows with `PARTITION BY` expressions, nested views) and random DML/compaction/truncation sequences across `N` seeds, checking refreshed storage against the live query.
- `ddl_random.py ICEBLOOD SEED STEPS [--catalog]`: random `CREATE TABLE AS`, `CREATE OR REPLACE`, `ALTER`, `DROP` and
  changes of rows, compared with DuckDB after every statement, and read by PyIceberg and DuckDB's Iceberg extension at
  the end. With `--catalog` the catalog needs a namespace `default`.
- `partition_paths.py ICEBLOOD [--seed N] [--rounds N]`: `COPY` with random expressions in `PARTITION_PATH`, up to 3,000 partitions. Every
  directory has to hold the rows that it does in DuckDB, or both have to refuse the statement.
- `whole_files.py ICEBLOOD SEED TABLES`: random `DELETE`s that take out whole files, compared with DuckDB. Each is tried
  with the data files moved away first, as metadata alone decides on most such files.
- `listed_twice.py ICEBLOOD SEED ROUNDS`: tables whose snapshots list a data file more than once, and files that another
  writer's position deletes leave empty, through `DELETE`, `UPDATE` and compaction in sessions that read them before. Compared
  with a model. Statements on entries that lost different rows may be refused.
- `collated_columns.py ICEBLOOD SEED TABLES`: tables whose text columns have a collation, with changes, partitions and sort orders
- `secure_views.py ICEBLOOD SEED N`: secure views whose hidden rows make expressions fail, read in many ways, against a table with the view's rows. `EXPLAIN` may not show what a view reads. With `ICEBERG_CATALOG_URI` in that REST catalog.
  by them, then filters, joins, groupings and top-N that don't name it, compared with DuckDB.
- `checked_columns.py ICEBLOOD SEED [TABLES]`: random `CHECK`s and `RETURNING` over columns with collations and of declared types, compared with DuckDB.
- `overlapping_keys.py ICEBLOOD SEED [TABLES]`: `INSERT OR IGNORE` with several keys that overlap, with much and little memory, compared with a model.
- `blooms.py ICEBLOOD SEED FILES`: Bloom filters of random columns of every type, looked up by DuckDB and by the format's rules.
- `sizes.py ICEBLOOD SEED TABLES`: tables with random limits for row groups, pages and dictionaries, filled, changed and compacted. Every page
  header is read and held against the limits, and PyArrow, DuckDB and PyIceberg read the rows. Ten tables take a minute.
- `filed_orders.py ICEBLOOD SEED ROUNDS`: random `INSERT`, `COPY` and sorted compactions with an order. Each file has to declare the order that it has, and no other, by PyArrow's values.
- `upkeep_speed.py ICEBLOOD DIR [--store URL] [--engines LIST] [--steps REGEX] [--memory GB]`: times `DELETE`, `UPDATE`, `MERGE` and upserts whose few rows lie in every
  file, compaction, `rewrite_manifests` and `expire_snapshots` on TPC-H's `lineitem` from DIR in iceblood, DuckDB and Spark, with peak memory, and with
  bytes and requests where `--store` names the simulator that `speed_catalog.sh` starts. All engines have to end with the same rows.
- `comments.py ICEBLOOD BUCKET`: `COMMENT ON` in the REST catalog below, which it starts, read back by PyIceberg.
- `name_case.py ICEBLOOD BUCKET`: tables, views and namespaces of that catalog whose names have capitals, read and changed by names in another case.
- `returning.py ICEBLOOD`: changes with `RETURNING` and with queries named before them, compared with DuckDB.
- `inserts_large.py ICEBLOOD [SEED [ROUNDS [ROWS]]]`: rows of random queries, more than a row group holds, inserted with
  much and little memory, with every column compared with DuckDB, many of them into tables with small files, several of which grow at once. Inserts that fail in their last rows must leave no file.
- `inserts_sorted.py ICEBLOOD [SEED [ROUNDS [ROWS]]]`: inserts with `ORDER BY` by random keys. The data files, read from
  front to back, must have the keys as DuckDB sorts them, and the same rows.
- `changes_large.py ICEBLOOD [SEED [ROUNDS [ROWS]]]`: random `UPDATE`, `MERGE` and `DELETE` of a million rows, with much and
  little memory, on tables of both versions, compared with DuckDB. Refused statements must leave no file, and rows of
  version 3 tables must keep their ids.
- `changes_speed.py [--rows N] [--memory MB] [--rounds N] [--steps WORD] ICEBLOOD...`: time and peak RSS of statements that
  change 1% to 100% of a table, for several builds side by side.
- `speed.py ICEBLOOD DIR [--store S3SIM_URL] [--steps WORD] [--large] [--format N]`: times `CREATE TABLE AS`, `INSERT`, `DELETE`, `UPDATE` and `MERGE` on
  TPC-H's `lineitem` and `orders`, from Parquet files in DIR, in iceblood and in DuckDB on the same REST catalog, with
  bytes and requests, and compares what both wrote as both read it. `--large` writes `lineitem` as a plain, a partitioned
  and a sorted table, changes 1% and 30% of the rows, and times both engines' queries on both engines' tables. `--shapes` has nested and wide rows,
  long texts, joins, windows, thousands of partitions and changes of most rows, on 20 million rows. `--codec zstd` has both engines write the same codec, as DuckDB takes Snappy by itself. `--copies OUT` times `COPY` to
  files instead: Parquet with several codecs, orders and partitions, CSV and JSON. `--files DIR` counts the new files and their bytes.
  `speed_catalog.sh` starts the catalog and the store; for tables on a local disk use `rest_catalog.py` with a folder, and `--open`.
- `change_requests.py LINEITEM_PARQUET NAME=ICEBLOOD..`: requests, bytes and time of `UPDATE`, `MERGE` and `DELETE` of several builds and
  DuckDB on tables that both wrote, over a fast and a slow link. `--sizes` counts the GETs by length, from the simulator's log (`GET /_sim/log`).
  Start `speed_catalog.sh` first.
- `row_order.py ICEBLOOD [N]`: whether `UPDATE` and `MERGE` of small tables with several files write new versions of rows in one order, whichever worker is first.
- `compacted_deletes.py ICEBLOOD SEED TABLES`: random partitioned tables with many delete files, compacted between inserts, deletes and updates, against DuckDB.
- `insertion_order.py ICEBLOOD [ROUNDS]`: whether `COPY` to Parquet, CSV and JSON, `CREATE TABLE AS` and `INSERT .. SELECT` keep the order of their source: random filters,
  joins and unions over 1 to 60 files, target file sizes from 100 kB, 1 to 32 workers. DuckDB checks order and rows.
- `union_order.py ICEBLOOD SEED N`: the same for `UNION ALL` of up to 6 branches that mix files, `range()`, joins and rankings, against DuckDB.
- `small_copies.py ICEBLOOD SEED N`: `COPY`, `CREATE TABLE AS` and `INSERT` of random queries with 60 to 400 MB of memory, over files of very different sizes: the rows, their order where the query or the files give one, and that files are sorted and whole.
- `text_order.py ICEBLOOD SEED N [first]`: the same for sources of 1 to 150 CSV, JSON, Avro (as Iceberg tables) and Parquet files, compressed or not, with a `UNION ALL` of several, 1 to 16 workers and little `--memory`. 0.2.0 fails about one in five. With `first` the first file or branch has most of the rows and all others wait for it.
- `encodings.py ICEBLOOD [SEED [ROUNDS]]`: random columns in every encoding that iceblood writes, read back by PyArrow,
  DuckDB and iceblood. `encodings_speed.py ICEBLOOD PARQUET_DIR [RUNS]` times the TPC-H or TPC-DS queries on tables
  written with the encodings chosen, with zstd throughout and without a codec.
- `summarize.py ICEBLOOD [SEED [ROWS]]`: `SUMMARIZE` of a file of random columns and of queries over it, compared with
  DuckDB's. Estimates are held against the exact values.
- `store_drop.py ICEBLOOD BUCKET`: drops tables and views in a store without a catalog, and looks at what is left.
- `small.py ICEBLOOD --store S3SIM_URL [--writers N,N,..]`: times `INSERT`s of 1 to 10,000 rows and small `DELETE`s, `UPDATE`s and
  `MERGE`s in a table of 2,000 files and 200 snapshots, in iceblood and in DuckDB, with requests and round trips. With `--writers`,
  that many sessions change one table at once: commits a second, the slowest statement, failed statements and wrong rows.
- `writers_race.py ICEBLOOD WRITERS`: many processes add one to the same row at once. None may be lost.
- `sessions.py ICEBLOOD SEED ROUNDS`: long sessions of the server and the shell in which tables and Parquet files change between queries,
  also by other processes, and earlier snapshots are read again, compared with DuckDB. 300 rounds take three minutes.
- `many_files.py ICEBLOOD SEED ROUNDS`: `COPY` with `PER_THREAD_OUTPUT`, `INSERT` and `INSERT` from the table itself into tables with small target files, so that several grow side by side, with failing rows, signals, results that outgrow `BIGINT` and two writers at once, against DuckDB. The files on disk must be those that the table names. 20 rounds take 1 to 2 minutes.
- `grouped_writes.py ICEBLOOD [SEED [ROUNDS]]`: random grouped `COPY` (Parquet, CSV, `PER_THREAD_OUTPUT`, `PARTITION_BY`), `CREATE TABLE AS` and `INSERT ... SELECT` covering 1 to 2M groups, 1 to 4 keys, texts, NULLs, nested types, `DISTINCT` aggregates, `list()`, `HAVING`, computed columns, `--memory 200` and unlimited, workers 1/4/16, deterministic file and row-group counts across repeats, type-widening restarts, and failure cleanup, against DuckDB.
- `waiting_texts.py ICEBLOOD [SEED [ROUNDS]]`: `INSERT`, `CREATE TABLE AS` and `COPY` into 400 or 1,000 partitions, where rows wait until the statement has run, from stored tables and `WITH` queries whose texts several steps and `UNION ALL` branches share. Each row's number says what its text must be. 24 rounds take half a minute.
- `outside.py ICEBLOOD SEED ROUNDS`: one server queries partitioned tables of about 300 files while other processes insert, delete, update, add, drop, rename, widen and swap columns, or replace the table, against DuckDB. It checks what planning keeps between statements. 40 rounds, about 300 queries.
- `spilled_windows.py ICEBLOOD SEED N`: `COPY`, `CREATE TABLE AS` and `INSERT` of windows whose partitions don't fit in `--memory`, against DuckDB: every row once, with the right values. For release builds.
- `refused.py ICEBLOOD`: what `CREATE OR REPLACE TABLE` and `ALTER TABLE` say when the catalog answers 409 although no other writer changed the table. The error has to carry the catalog's message, and a replacement with rows mustn't remove the branch `main`. Takes 4 seconds. Needs pyiceberg and boto3.
- `stopped_commits.py ICEBLOOD [STOPS [SEED]]`: SIGINT and SIGTERM around the commit of small `INSERT`, `UPDATE`, `DELETE` and `MERGE` statements, in a directory and in the REST catalog of `rest_catalog.py`. A table must keep every file that it names, and a stopped statement must leave none in a directory. 400 stops take 30 seconds. Needs pyiceberg and boto3.
- `stopping.py ICEBLOOD S3SIM [WORD]`: Ctrl-C at each request that a `SELECT`, `INSERT`, `DELETE`, `UPDATE`, `MERGE` and `CREATE TABLE AS`
  make to a catalog and a store. Reads must end at once, and what the statement says must be true of the table. It takes two minutes.
- `writers_random.py ICEBLOOD SEED`: random statements of six writers at once on one table. Every snapshot must have the
  rows that DuckDB gets from the same statements in the order of the snapshots. `writers_random.py ICEBLOOD appends`:
  `UPDATE`s of 3 million rows beside `INSERT`s into another partition, for comparing two builds.
- `many_commits.py ICEBLOOD [COMMITS [KIND.. [--catalog]]]`: how the time of one-row `DELETE`, `UPDATE`, `MERGE` and `INSERT` grows with the
  commits before them, in versions 2 and 3, with the rows compared with a model. 720 commits of each take about a minute.
- `metadata_costs.py ICEBLOOD [starve] [manifests] [converge] [clustering]`: an `UPDATE` beside appends to another partition,
  manifests read by a one-row `DELETE`, compactions one after the other, and a query before and after `rewrite_manifests`.
  Prints what it measured. `manifests` and `clustering` need `strace`; `starve` takes up to three minutes, the rest seconds.
- `large_table.py ICEBLOOD`: the same kinds of statements on 3 million rows, timed, with the results compared with
  DuckDB's.
- `rest_catalog.py PORT S3_ENDPOINT BUCKET`: a small Iceberg REST catalog that takes commits. A folder in place of the endpoint puts tables on the local disk. PyIceberg applies them,
  so a commit it finds wrong is refused. With `FLAKY=5` in the environment every fifth commit is made but answered
  with an error, as when the answer is lost. It takes format v3 and commits of several tables at once.
- `by_type.py ICEBLOOD`: keys, `ON CONFLICT`, `UPDATE`, `MERGE`, `DELETE`, partitions, and defaults with the smallest and largest value of each type, against DuckDB. Takes 25 s.
- `constraints_random.py ICEBLOOD SEED [TABLES [STATEMENTS]]`: random changes of tables with PRIMARY KEY, UNIQUE and CHECK. Each also runs in DuckDB on a table without constraints: if that one then breaks one, iceblood must have refused the change, and otherwise not.
  At the end three sessions insert the same keys at once.
- `merge_sources.py ICEBLOOD [SEED [N]]`: `MERGE`, `INSERT .. ON CONFLICT`, `INSERT OVERWRITE` (static and dynamic, on partitioned tables too), `UPDATE .. FROM`, `DELETE .. USING`, `CREATE TABLE AS` and `COPY` from random sources: windows in the order of a file,
  groupings that share a scan, every kind of join, set operations, `LIMIT`, recursive queries, `PIVOT`, `UNPIVOT`, range joins, `ENUM`s, stacked windows, one below another. The tables and files must hold what DuckDB's do. `python3 merge_sources.py ./iceblood 1 150`
- `trigger_chains.py ICEBLOOD SEED [ROUNDS [STATEMENTS]] [--catalog]`: random triggers over a chain of tables with keys, CHECK constraints and generated columns, and the statements and
  transactions that fire them, against DuckDB. With `--catalog` transactions change several tables of the catalog that `ICEBERG_CATALOG_URI` names.
- `turns_random.py ICEBLOOD SEED [STEPS [--catalog]]`: transactions of three sessions that interleave at random on one table. A model of
  snapshot isolation in Python says what each query must see and what the table has after each `COMMIT`.
- `triggers_random.py ICEBLOOD SEED [ROUNDS] [-v]`: random triggers, before and after, for each statement and each row, with transition tables, that
  fire each other or fail, and random writes that fire them, alone or in transactions. All tables are compared with DuckDB's after each. Needs PyIceberg
- `renames.py ICEBLOOD [SEED [ROUNDS]]`: `ALTER TABLE .. RENAME TO` in a folder. Random changes and renames against a model with all snapshots, a rename stopped between its two steps, renames killed at any moment, renames beside another process that inserts, and two processes that rename, some killed, beside two that insert.
- `stopped_drops.py ICEBLOOD [ROUNDS]`: `DROP TABLE` in a folder, killed or stopped while it removes the files. What a killed one left goes with the next `DROP TABLE` or `DROP SCHEMA`, and `DROP SCHEMA` waits for one that is only slow.
- `sequences_race.py ICEBLOOD [--seed N] [--writers N] [--steps N] [--rounds N]`: stored sequences, in a folder and in a catalog. Random ones used from one session at a
  time against DuckDB, then many sessions that take numbers at once in queries, inserts, transactions, and statements that fail, where no number may come twice. Takes 5 s.
- `view_names.py ICEBLOOD SEED [VIEWS]`: which tables views read, made at random in several schemas whose tables have the same names, against DuckDB, in a folder and
  in a catalog. Takes 3 s.
- `writes_within.py ICEBLOOD SEED [STEPS]`: statements with `INSERT`, `UPDATE` and `DELETE` inside `WITH`, made up at random over two
  tables, against DuckDB, alone, in transactions and with errors. Starts `rest_catalog.py`, if PyIceberg is there.
- `overwrites.py ICEBLOOD SEED ROUNDS`: random `INSERT OVERWRITE` (static and dynamic) over unpartitioned and partitioned tables
  (identity, day, bucket, truncate; nulls in partitions; format v2 and v3; position and equality deletes), through `rest_catalog.py`
  and in `--folder`, compared with a Python model and PyIceberg (including time travel to the snapshot before), plus self-reads,
  concurrent writer races, rollback, empty queries, and refusals.
- `write_options.py ICEBLOOD`: per-statement write options (`snapshot-property.*` and `commit-empty`) across `INSERT`, `INSERT OVERWRITE`
  (static and dynamic), `UPDATE`, `DELETE`, and `MERGE` through `rest_catalog.py` and in `--folder`, including empty-only tables,
  branches, `WITH` writes, `ON CONFLICT`, rebased transactions, `table_changes`, `expire_snapshots`, incremental materialized views,
  search indexes, non-Iceberg refusals, and read-back by PyIceberg and DuckDB's Iceberg extension.
- `duckdb_ext_dir.py`: loads DuckDB's Iceberg extension from PyPI, for `dml_random.py` and `ddl_random.py`.

Two deliberate differences from DuckDB: a row that several source rows match counts once, and a `MERGE` that would
update such a row is an error.

Twenty writers through a catalog that loses answers, over moto's stand-in for S3:

```sh
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_REGION=us-east-1
moto_server -H 127.0.0.1 -p 5555 &
curl -X PUT http://127.0.0.1:5555/lake
FLAKY=5 python3 tests/writes/rest_catalog.py 8181 http://127.0.0.1:5555 lake &
ICEBERG_CATALOG_URI=http://127.0.0.1:8181 python3 tests/writes/writers_race.py ./iceblood 20 --catalog
```
