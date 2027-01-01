# Checks of the server from outside

They talk to a running `iceblood serve` with pyarrow, Polars and DuckDB. Linux only (`pgrep`, `/proc`), with `openssl`.

    pip install pyarrow polars duckdb pyiceberg[sql-sqlite] numpy
    blood build iceblood.main -o /tmp/iceblood
    python run.py /tmp/iceblood            # all of them, about five minutes
    python run.py /tmp/iceblood hard wide  # some of them

`run.py` makes the tables on first use (about 6 million rows, in `/tmp/iceblood-test-warehouse` or
`$ICEBLOOD_TEST_WAREHOUSE`), starts servers on ports 8123 and 8443, which must be free, and exits with 1 if a check fails.

| Script | What it checks |
|---|---|
| `make_tables.py` | Makes the two Iceberg tables with PyIceberg |
| `check.py` | Every type, over 1, 3 and 8 streams with each codec, against the Parquet file, read by pyarrow, Polars and DuckDB. Errors |
| `wide.py` | Numbers past 64 bits |
| `intervals.py` | Intervals alone and in lists, structs and maps |
| `params.py` | Query parameters of every type, wrong ones, and 300 requests with one bit flipped |
| `many_queries.py` | 9,800 small queries in a row and side by side, none refused |
| `cancel_joins.py` | Cancelling in the middle of large joins, within a second and without killing the engine |
| `crash.py` | Engines killed while they send, and a client that leaves. With a crash build (below), crashes beside other queries |
| `crashed.py` | A client hears within 5 s that the engine with its query crashed, and the engine writes no core dump. Linux only, starts its own server |
| `descriptor_table.py` | The command, the server, its engines and the ADBC driver (second argument) grow the kernel's descriptor table once, before they have threads. Shows first how long opens stall without that. Linux only, starts its own server |
| `chaos.py` | Writers, transactions, readers and malformed requests, with statements cancelled and engines killed or stopped at random: every whole answer is right, no batch or transaction is lost, doubled or halved, each write's outcome is reported truthfully, and no process, descriptor or file stays behind. `chaos.py SEED SECONDS`. Linux only, starts its own server |
| `kept_names.py BIN S3SIM SEED N` | Parquet files and Iceberg metadata named by URL on simulated S3 (`blood build s3sim_app.main --release -o s3sim`), overwritten from outside between the statements of three servers, one for each setting of `validate_external_file_cache`: no old answers where files are validated, no mixed or returning versions where they aren't |
| `states.py` | Random queries, changes, upserts, `ALTER`, `RENAME`, defaults, triggers, `CREATE OR REPLACE`, `DROP`, compaction, snapshot expiry, a view and transactions of many clients on the same tables, while engines are killed and statements cancelled. PyIceberg reads the tables after every commit and DuckDB replays the statements: each answer fits a moment between the start and the end of its query, each commit is what its statement makes of the table before it, and each outcome is reported truthfully. Through a REST catalog, with `--folder` without one, or with `--store S3SIM` in the simulated object store. `FLAKY=5` makes the catalog lose every fifth answer. Starts its own servers |
| `overlaps.py` | Two changes that overlap in a fixed order: rows written while another client adds a constraint, or a column with a default, obey it, and what triggers of several clients do to one table in a folder is reported truthfully. A table that is replaced while a statement of a transaction starts ends it with a conflict. Starts its own servers and catalog |
| `stuck.py` | An engine that ignores a cancel, or whose client left, is ended and replaced. Starts its own server |
| `waiting.py` | With 1,500 queries waiting for one, `GET /v1/server` answers within a second and none is refused; they start in the order of arrival, and those cancelled or left end at once. `--max-waiting`, `--wait-timeout`, and the limits on other waits. Starts its own servers |
| `clients.py` | A long query, asked again and again beside 200 of another client, waits for one turn and not for all of those before it; short ones likewise. 400 idle connections hold under 20 MB, and TCP keepalive runs on each. Only on Linux. Starts its own servers |
| `alone.py` | A grouping that runs alone holds more than a quarter more than with half of `--total-memory`, and one that comes later is done before the first is, as that gives memory back. Starts its own servers. Only on Linux |
| `keeps.py` | An engine keeps the memory of a large grouping for the next query while more than half of the machine's is available, and gives it back after 10 s without one. Starts its own server. Only on Linux |
| `crowded.py` | A grouping beside small queries gets the memory that they leave, 8 clients with groupings never hold more than all of it, and engines that rest give theirs back. Starts its own server. Only on Linux |
| `trials.py` | While a long query has the only place, short ones are answered in under 0.4 s, also those of tools over MCP, which get their turns in one order with the others. A long one that waits is tried, keeps its place in the queue, and can be cancelled or left. A hundred equal long ones don't delay a new short one, and the engine of a long one gets a lower priority; writes aren't tried. `--max-waiting 0` still refuses. Starts its own servers |
| `equal.py` | Equal queries of the same moment run once: 12 take less CPU than 2.6 runs. Reads beside commits see every commit made before them, random numbers and times are each client's own, equal changes are all made, failures and large answers too. The query goes on when its own client cancels or leaves, stops when all have, and a killed engine costs one client its answer. Starts its own server |
| `small_caches.py [SEED [SECONDS [CACHE_MB]]]` | Eight clients read the same files through a page cache of 1 to 40 MB, some queries again and again: every answer is DuckDB's. Starts its own server |
| `defaults_race.py ICEBLOOD SEED SECONDS` | `INSERT`s that leave columns out, while others add, drop and rename these, change their defaults, replace the table and compact it. Each value has to be a default that the column with that field id had while the `INSERT` ran |
| `equal_changes.py [SEED [SECONDS]]` | Twenty clients ask equal queries beside changes that a shared answer could miss: `UPDATE`, `MERGE`, a transaction, replaced tables and views, a view below a view, renamed columns, a new Parquet file. No answer is older than its question. Starts its own server |
| `equal_waiting.py ICEBLOOD S3SIM [TURNS]` | Equal queries that wait for the only turn, over a table in simulated S3: one that is asked after a commit sees it, although another query looked at the table since the first of them was asked. Starts its own servers |
| `shared_memory.py [SEED [SECONDS [CLIENTS [TOTAL_MB]]]]` | Sorts, joins, groupings and windows of many clients, whose memory limits rise and fall as others come and go, some of whom leave: every answer is DuckDB's, from memory or from files. Starts its own server |
| `shared_cache_limit.py` | With a shared `/dev/shm` cache, a lone grouping spills under `--total-memory` instead of adding the full `--cache-memory` pool to its private memory limit. Starts its own server. Only on Linux |
| `stalled.py` | With 200 clients that stop reading their results, others are answered within a second, 128 of the 200 are kept, and a slow reader from another address gets everything. Starts its own server |
| `flight.py ICEBLOOD` | Arrow Flight and Flight SQL with pyarrow and the ADBC driver: types, large and slow answers, transactions, prepared statements, cancelling, TLS, and who may do what. Then clients that break HTTP/2, flood the server, never sign in, send bodies without an end or don't read. Needs `adbc-driver-flightsql`. Linux only, starts its own servers |
| `three_ways.py ICEBLOOD SEED N` | Random queries and changes over HTTP, PostgreSQL's protocol (text and binary) and Flight SQL, over a table with a column of every type: equal rows, types, errors and tables. Then all of them at once, beside clients that cancel, stop reading and hang up. Needs `pyarrow`, `adbc-driver-flightsql` and `psycopg` 3 |
| `full.py` | 400 clients on a server that takes 120 connections: all get all their answers, also beside 300 silent connections. Starts its own server |
| `spool.py` | A slow reader whose result has no room on the disk: another query gets its turn after 10 s, and the slow one ends with 53100. A steady reader at 30 MB/s gets everything, and with room nobody waits. Starts its own servers |
| `streaming.py` | Results of 6 million rows sent while their query runs: every row once over 1 to 4 streams and each codec, joins, unions and spilled sorts, a reader that stops while another query needs the only turn, clients that leave, cancelling, an error and a killed engine in the middle, and no files left. Starts its own servers |
| `numbered.py` | A query using a stored sequence returns more than fits in the Arrow queue and advances the sequence once per row. `numbered.py ICEBLOOD`, run by `quick.sh`, starts its own server |
| `streamed.py` | Random queries with large results, in and out of transactions, over 1 to 16 streams and each codec: the rows and types are those of the same query sorted, which isn't sent while it runs, and of DuckDB. `streamed.py ICEBLOOD SEED SECONDS`, a short run of it in `quick.sh`; starts its own server |
| `broken_streams.py` | Large results cut short: engines killed or stopped, statements cancelled or failing late, readers that pause, crawl and leave. Streams that all end as whole ones have every row once, the query's state says what happened, and nothing stays behind. `broken_streams.py ICEBLOOD SEED SECONDS`, not part of `run.py`. Linux only, starts its own server |
| `soak.py` | Two hours of short and heavy queries, large results, MCP tools, writes, cancels and killed engines, watching latency, memory, threads, descriptors, `/dev/shm` and temporary files for growth. Not part of `run.py` |
| `hard.py` | Malformed requests, cancelling, 48 clients at once, HTTPS and tokens |
| `greedy.py` | Connections that are silent, never finish what they send or never read keep nobody out, and a slow reader gets everything. Starts its own servers |
| `limit.py` | A query that needs more than `--engine-memory` ends its engine and nothing else. Linux only. Starts its own server |
| `spill.py` | `--memory` with a small cache: the same answer from spilled rows, and no files left after an engine or the server is killed. Starts its own servers |
| `transactions.py` | Transactions over HTTP: isolation, ownership, conflicts, idle timeout, slots, engine crashes before and after commit, repeated commits and their limits, outcome retention, maximum duration, ten concurrent clients. Starts its own servers |
| `wakeups.py [RUNS]` | Lost-wakeup stress test: thousands of concurrent short queries on few (2) and many (16) workers, plus back-to-back CLI batches with cache on and off, verifying answers against DuckDB with tight timeouts so no query hangs. Starts its own servers |
| `perf.py` | Prints transfer speed for each codec and number of streams. Checks nothing |
| `auth.py` | OIDC, API keys, local/temporary passwords, capability exchange, Browser SSO and principal isolation. Starts its own server |
| `access.py` | Table-level access rules across HTTP, MCP and PostgreSQL wire, listings, error indistinguishability, admin-only features and concurrent cache isolation. Starts its own server |
| `same_without_rights.py ICEBLOOD [SEED SHARE]` | What a caller without rights learns: a server with hidden tables, sequences, indexes, triggers and comments and one without them give it the same rows, schemas and errors, for reads, changes and listings over HTTP, PostgreSQL's protocol, Flight SQL, ADBC and MCP. `SHARE` percent of 2,200 statements per protocol. Needs `pyarrow`, `psycopg2` and `adbc-driver-flightsql`. With `DO=1` each statement runs inside a `DO` block that catches its error. |
| `hidden_tables.py ICEBLOOD` | 317 statements about tables that the caller has no right on, over HTTP, `/v1/schema` and MCP, in a folder and in a REST catalog: they answer as for tables that don't exist, show no names or values, and change nothing. Needs `pyiceberg`. Starts its own server |

Some of `hard.py` and `check.py` only prints answers for a person to read, such as those to malformed requests.

A crash build is one where a query can crash its engine on purpose. In `run` of `pkg/server/answer.blood`, before
`execute` is called, add this and never commit it:

    if text.contains("crash_now") {
        let empty: Vec<u64> = []
        let _ = empty[text.len()]
    }
