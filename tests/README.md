# Check scripts

Scripts that compare iceblood with DuckDB and PyIceberg: random statements, whole suites, and the data they
need. They are Python because those engines are; iceblood and its build are not, and use nothing in this
folder. The unit tests are in the packages, in Blood (`blood test`).

The scripts need Python 3.12 or later: many nest quotes inside f-strings (PEP 701), a syntax error before that.

```sh
blood pkg fetch
blood build iceblood.main --release -o iceblood
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
PATH=$PWD/.venv/bin:$PATH tests/quick.sh ./iceblood
```

`quick.sh` runs the random checks with fixed seeds, in under a minute. It runs on every pull request too
(`.github/workflows/compare.yml`). The rest is in the folders:

| Folder | What it checks |
|---|---|
| [sql-compare](sql-compare/README.md) | Random queries of many kinds, TPC-H and TPC-DS, and times, against DuckDB |
| [syntax](syntax/README.md) | Every form of a query in DuckDB's documentation, and random ones in its own syntax, against DuckDB |
| [oracles](oracles/README.md) | SQLancer's oracles on random databases and queries, without another engine, and how many seeded planner bugs they find |
| [logic](logic/README.md) | DuckDB's own test suite, fetched at a pinned version, and other sqllogictest files |
| [reals](reals/README.md) | Doubles with NaN, the infinities and both zeros, against DuckDB |
| [match](match/README.md) | Random row patterns (`MATCH_RECOGNIZE`) against a plain matcher and DuckDB 2.1, and times |
| [functions](functions/README.md) | Every SQL function with random arguments, answers and errors, against DuckDB |
| [expressions](expressions/README.md) | Times over text, JSON and times, and which predicates prune row groups, against DuckDB |
| [types](types/README.md) | Every data type in every kind of use, and times by type, against DuckDB |
| [zones](zones/README.md) | `AT TIME ZONE` in every time zone around every change of clocks, against DuckDB |
| [wide](wide/README.md) | TPC-H and TPC-DS with other values, and with the engine's shortcuts turned off |
| [conformance](conformance/README.md) | Test files, tables and expected answers of parquet-testing and the Iceberg projects; tables exchanged with Spark, Trino, Flink, PyIceberg and DuckDB, checked against the Iceberg specification |
| [plain-parquet](plain-parquet/README.md) | Parquet files by path, URL and pattern, and writing them, against DuckDB |
| [ducklake](ducklake/README.md) | DuckLake catalogs in SQLite and PostgreSQL: random ones, ones that change meanwhile, and servers that break the protocol, against DuckDB |
| [table-sources](table-sources/README.md) | `ATTACH` of tables in another format over the simulated S3 store: names, lists, and requests |
| [variant](variant/README.md) | Variants, shredded or not, and geometries, against DuckDB |
| [fts](fts/README.md) | Full-text search with and without its index, against a second writing of the word rules |
| [vector](vector/README.md) | Vector search against DuckDB, and what its design was measured on |
| [plan-differences](plan-differences/README.md) | Where the plan of a query looks worse than DuckDB's, by EXPLAIN alone |
| [rewrites](rewrites/README.md) | Which rewrites fire and which steps run for each query of TPC-H, TPC-DS, ClickBench and [events](events/README.md), against what is committed |
| [shapes](shapes/README.md) | Times of 85 queries of one operator each, ranked by ratio to DuckDB's |
| [engine-gaps](engine-gaps/README.md) | Query shapes that Velox, Photon or DataFusion optimize, timed against DuckDB |
| [memory](memory/README.md) | Nothing by itself: measures designs for count(distinct), buffers, wide strings and memory shares |
| [exec](exec/README.md) | Times of two builds taking turns |
| [page-cache](page-cache/README.md) | Repeated queries on one server give the first answer again |
| [scan-compare](scan-compare/README.md) | Answers and bytes read over the simulated S3 store, against DuckDB |
| [scan-random](scan-random/README.md) | Random filters over strings, binaries, UUIDs, wide decimals, structs and time zones |
| [file-skipping](file-skipping/README.md) | Files opened, bytes and answers for 73 filters and aggregates, against DuckDB, and partitions whose values wrap round |
| [nested](nested/README.md) | Lists, structs, maps, lambdas, `UNNEST`, correlated subqueries, changed schemas, default values |
| [cloud-stores](cloud-stores/README.md) | Google Cloud Storage, Azure, web servers, and where AWS credentials come from |
| [damaged](damaged/README.md) | Real Parquet, ORC, Avro, CSV and JSON files and Iceberg tables with a few bytes changed: an error, or the right rows |
| [formats](formats/README.md) | ORC and Avro files and version 1 tables, against the same rows in Parquet. Needs Java |
| [dbt](dbt/README.md) | dbt's own test suite for adapters, on a REST catalog, a folder and a server |
| [polaris](polaris/README.md) | A real Apache Polaris: `init.sql`, views, maintenance and random changes |
| [rest-catalog](rest-catalog/README.md) | REST catalogs: kinds of credentials, table keys, keys that run out during a query, and several catalogs at once |
| [sql-catalog](sql-catalog/README.md) | SQL catalogs in a real PostgreSQL, shared with PyIceberg and Spark: turns, races, lost connections, logins and rights |
| [lakekeeper](lakekeeper/README.md) | Reads and changes of tables through a real Lakekeeper, by hand |
| [wasm](wasm/README.md) | The WebAssembly build in Chromium: TPC-H and TPC-DS answers and times against DuckDB-Wasm, catalogs, files, errors and spilling |
| [distributed-gate](distributed-gate/README.md) | Queries split over several workers (experimental), against one node: TPC-H, random queries, lost workers |
| [benchmark](benchmark/README.md) | Nothing by itself: sets the machine up for `apps/bench` and ranks its results |
| [events](events/README.md) | Latency, CPU time, peak RSS and bytes of analytics query shapes on synthetic event tables, against DuckDB and between builds |
| [mcp](mcp/README.md) | `iceblood mcp` and `/mcp`: tools, rights, tasks, skills, notebooks and cancelling, in two revisions of the protocol |
| [docs](docs/README.md) | The SQL examples in `docs/`, links between its pages, and the measurements in the performance guide |
| [estimates](estimates/README.md) | The planner's expected rows against real ones, and pruning by values from elsewhere in the query, against DuckDB |
| [academic](academic/README.md) | What the ideas from papers would save, before building them |
| [range-joins](range-joins/README.md) | Pruning and speed of inequality joins against DuckDB |
| [runtime-filters](runtime-filters/README.md) | What a big scan reads under equality, semi, anti and top-N joins, against DuckDB |
| [hash-joins](hash-joins/README.md) | Hash joins by build size, build side and shape, against DuckDB |
| [parquet-decoding](parquet-decoding/README.md) | Decode times by encoding, codec and row group size, against DuckDB |
| [lakehouse](lakehouse/README.md) | Estimates, memory by partition and manifest decoding, for the research on lakehouse engines |
| [remote](remote/README.md) | Times, requests and bytes over HTTPS with the delays of a remote store |
| [security](security/README.md) | Small files made to take all time or memory, which must be refused at once, and odd ones that are right |
| [shared-cache](shared-cache/README.md) | Queries side by side on a server whose engines share a cache, and pairs that could wait for each other |
| [memory](memory/README.md) | Peak private memory of queries under a low `--memory`, and the error past it |
| [shell](shell/README.md) | The interactive shell on a pseudo-terminal: editing, history, Ctrl-C, dot commands, and scripts from a pipe |
| [notebook](notebook/README.md) | The engine process behind the notebook's window: results, errors, the sidebar's names, cancellation |
| [server](server/README.md) | `iceblood serve` from outside: every type, bad requests, crashes, cancelling, memory limits |
| [tracing](tracing/README.md) | Profiles, and traces through a real OpenTelemetry Collector and past broken ones; what they cost |
| [python](python/README.md) | The Python package: values, parameters, errors, Ctrl-C, transactions, crashes, forks and threads |
| [adbc](adbc/README.md) | The ADBC driver from Python, against the server and against one that misbehaves |
| [adbc-attach](adbc-attach) | Databases attached with `TYPE adbc` through real drivers: `attach.py BINARY` checks statements, errors and secrets, `typed.py BINARY [SEED [QUERIES]]` random filters and joins on columns of 20 types. Databases without a driver or server on the machine are skipped |
| [history](history/README.md) | Earlier states of tables, and metadata tables, against PyIceberg |
| [writes](writes/README.md) | `CREATE TABLE`, `INSERT`, `DELETE`, `UPDATE`, `MERGE`, `TRUNCATE`, and commits through a REST catalog |
| [maintenance](maintenance/README.md) | Tables that iceblood has maintained, read by other engines |
| [spark](spark/README.md) | Spark and iceblood changing the same tables in turn through a REST catalog. Needs Java and Maven |
| [security](security/README.md) | Attacks on servers and through catalogs, each of which has to be refused |
| [proofs](proofs/README.md) | Proofs with an SMT solver: pruning and sort keys on the LLVM IR of the compiled code (needs LLVM), the planner's filters for every row, commits by induction; whole queries over all small tables |
| [lint](lint/README.md) | Blood's linter, against a list of what was there before |

A pull request that says "compared with DuckDB" or "read back with PyIceberg" adds the script that did it, here,
with a line in its folder's README. A script takes the binary as an argument, keeps its files in a temporary
directory, ends with an error when something differs, and holds no real credentials.
