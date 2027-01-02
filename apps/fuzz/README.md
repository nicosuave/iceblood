# Fuzzers

Coverage-guided fuzzing of everything that reads bytes from outside: file formats, table metadata, SQL and requests. The package
exports `LLVMFuzzerTestOneInput`, and `run.py` links it with [libFuzzer](https://llvm.org/docs/LibFuzzer.html). Nothing that ships
depends on it.

```sh
pip install -r tests/requirements.txt                    # pyarrow, DuckDB and fastavro write the seeds
python3 apps/fuzz/run.py all --seconds 600               # every target for 10 minutes, one process per core
python3 apps/fuzz/run.py parquet sql_run --asan          # with AddressSanitizer
python3 apps/fuzz/run.py snappy lz4 zstd --asan          # after a change to a decompressor: builds in a minute
python3 apps/fuzz/run.py mcp edits tokens notebook --asan # messages, edits, tokens and files: builds in a minute too
python3 apps/fuzz/run.py parquet FILE                    # one input again, with the outcome of each statement
```

It needs Clang with its runtime libraries (`libclang-rt-18-dev` on Ubuntu). A failure is a trap, a crash, an input that takes over
10 s, or memory over 2.5 GB. An error is not: a damaged file is to be refused. Each kind of failure is listed once with its smallest
input. Corpora, failures and logs stay in `$TMPDIR/iceblood-fuzz` (`--work`), so the next run goes on from what the last one found.

| Target | Input |
|---|---|
| `parquet` | A Parquet file by path: whole, by statistics, and with filters on numbers and strings |
| `table_parquet`, `table_orc`, `table_avro` | The data file of an Iceberg table |
| `position_deletes`, `equality_deletes` | A delete file |
| `vector` | The bitmap of a deletion vector, in a blob whose length and checksum are right |
| `one_manifest`, `list_of_manifests`, `table_metadata` | Iceberg metadata, read by queries and by the metadata tables |
| `sql_text` | Lexer and parser |
| `sql_run` | Statements over a table: binder, planner and operators |
| `accents_text`, `accents_run` | A statement that is parsed or run again with characters of two to four bytes in, before, after and instead of each of its tokens. Where these are in a comment, the outcome must stay |
| `csv`, `json` | Text files, with types detected and as text |
| `arrow` | Arrow IPC streams and the parameters of a request |
| `http` | Heads of HTTP requests |
| `adbc` | What a server answers to the ADBC driver: heads, chunks, JSON and Arrow streams. The exported arrays are read as a C client would |
| `ducklake` | A DuckLake catalog's SQLite file and its write-ahead log, whose checksums are made right |
| `ducklake_rows` | What the tables of a DuckLake catalog in PostgreSQL say, as text: versions, paths, types, statistics, inlined rows |
| `duckdb` | Edits of a DuckLake catalog in a DuckDB file, one for each codec, and its log. The checksums of blocks and entries are made right |
| `mysql_rows` | The input of `ducklake_rows`, in MySQL |
| `encrypted` | A data or delete file of a DuckLake table in the parts that are encrypted apart: footer, page headers and pages. The target encrypts them |
| `postgres`, `mysql` | All that a server of PostgreSQL or MySQL sends, from its login on |
| `geo` | GeoParquet's metadata in a Parquet file with geometries and a covering column |
| `collation` | A language tag and texts. A text has the same key whatever was compared before |
| `mcp` | Messages of a client of the MCP server and its headers. Each request gets one answer: JSON, with its id |
| `edits` | A notebook and a model's edits of it. The written file has to read as the same cells |
| `notebook` | A notebook's file. What is saved has to read as the same cells, and charts are drawn over infinite, missing and odd values |
| `tokens` | An access token, and a provider's keys. Only tokens that were signed are accepted |
| `answers` | What happens to the answers of a REST catalog and a store while a table, a folder of files and a listing are read |
| `catalog` | One answer of a REST catalog: its configuration, tokens, keys, listings, tables, views or errors |
| `changes` | One file of metadata or deletes of a table that is changed, maintained and dropped. No file of another table may change |
| `commits` | What a REST catalog and a store do while tables are written: lost, late, repeated and damaged answers, a failure or the end of the process at any request, and other writers in between |
| `copies` | A Parquet, JSON or CSV file that is copied to Parquet and to an Iceberg table, inserted from and deleted from; the copies must have the rows of the source |
| `snappy`, `lz4`, `zstd` | A compressed block, against a second decoder: the same bytes or both refuse it, and nothing written outside of the output |

## How it works

- **Isolation:** files are in memory (`std.sys.MemFs`), the network is simulated, and there are no processes or environment
  variables. An input such as `COPY t TO '/etc/x'` changes nothing.
- **Seeds:** `seeds.py` generates a small valid file for each type, encoding, codec and page version. Those with `VARIANT` columns come from DuckDB. SQL starts from the statements
  of the unit tests and the examples in `docs/functions`, with a dictionary of all function names. No corpus is committed.
- **Mutations of SQL:** `mutate.blood` drops, repeats, moves and replaces whole tokens and bracketed pieces, and takes pieces from other inputs. One in three
  mutations is libFuzzer's own. The `accents` targets change three tokens of an input, chosen by its hash, and all of them when one file is run.
- **Tables:** one file of the table is the input. Where the manifest states its size, the target writes the input's, or every
  input of another length would be refused before it is decoded.
- **Answers:** `answers.blood` is a catalog and a store in memory. The input says which requests get an answer that is cut, late,
  redirected, in chunks, of a wrong length or range, or has another body. If only the way was bad and not the bytes, rows must be
  those of a run without any fault, or the statement must fail. Time is simulated, so timeouts of minutes take milliseconds.
- **Lakes:** `lakes.blood` answers as a PostgreSQL server that knows the few conditions of DuckLake's reader. DuckDB's extension
  `ducklake` writes the catalogs that the seeds are made of, so `seeds.py` downloads it once.
- **Commits:** `commits.blood` adds a catalog that applies commits and a store that takes conditional and multipart writes, or tables in a
  folder of the store. After each statement and at the end, two sessions and a fresh one read the tables. A statement that succeeds must
  have its rows there once, one that fails must have left nothing, and only one that says that the outcome is unknown may have done
  either.
- **Decompressors:** the last three targets are in `apps/fuzz_codecs`, without the engine, as those of the MCP server and the notebook
  are in `apps/fuzz_protocol`. They run 10,000 inputs a second and more,
  and their input has no spare capacity behind it, so AddressSanitizer sees any read past its end.
- **Coverage:** `cc.sh` is Blood's C compiler for the build. Packages that parse bytes also record comparisons, so that libFuzzer
  finds magic numbers and lengths; the planner and operators only count edges, which makes runs 2 to 3 times faster.
- **Limits:** one worker, 256 MiB of memory. For races between workers see below.
- **Traps in a worker task** show as an input that never ends, since the statement waits for the task. The same statement in the CLI
  prints the trap.

## Races between workers

The targets have one worker. ThreadSanitizer runs on the CLI instead, with any test script that takes a binary:

```sh
export BLOOD_CC=$PWD/apps/fuzz/tsan_cc.sh TSAN_OPTIONS="log_path=$PWD/races:exitcode=0"
blood build apps/iceblood --release --tsan --db /tmp/tsan-store -o iceblood-tsan    # 8 minutes on 4 cores
python3 tests/shapes/shapes.py ./iceblood-tsan --rows 1000000 --runs 1
bash tests/quick.sh ./iceblood-tsan
```

Queries take 10 to 50 times as long. `tsan_cc.sh` makes the release of a `Shared` value acquire as well: the last owner
synchronizes by a fence, which ThreadSanitizer doesn't know, so without the script it reports races where memory of a shared value
is used again. Checks that limit the address space (`security/files.py`) or start `iceblood serve`, whose engines are forked, fail.

A fix comes with a unit test of the package it is in. Crashes are not described in issues or pull requests before their fix is merged.
