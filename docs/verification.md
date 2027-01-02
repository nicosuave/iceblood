# Verification

Property, differential and model tests built on Blood's [`pkg/verify`](https://github.com/anomalyco/blood/tree/v0.0.30/pkg/verify). They run with `blood test pkg/NAME` and in CI on Linux, macOS and Windows.

## Setup

- **Dependency:** `cd pkg/NAME && blood pkg add verify --test` adds `verify` to the package's `test_deps`. `package.lock` pins its commit. It is not linked into any binary, but Blood verifies the lock on every build, so a new clone needs `blood pkg fetch` first.
- **File names:** models are in `*_model_tests.blood`. Properties live beside unit tests or in `*_props_tests.blood`. The scalar reference decoders are in `naive_tests.blood`.
- **Seeds:** CI runs fixed campaigns. Increase `trials` or change the seed to search further. A manual Compare run includes an additional sweep of object read plans. Reproduce the range with `blood test pkg/objstore -k "every wanted byte" --seeds 8:100` and reproduce a failure with `--seed S`. A root that takes a tape can also use `--fuzz 100` and `--replay TOKEN` in the VM.
- **Replay:** `verify.property` shrinks a false result and `verify.compare` shrinks a mismatch. Copy the reported `bt1_` token into `replay: "TOKEN"` in that property's options to run just that input. For a regression, remove `replay` and add `regress: ["TOKEN"]` to run it before the generated cases. See [the histogram cutoff](../pkg/exec/cutoff_tests.blood) for a tape built from explicit choices. A change to the generator can invalidate a tape. Keep an explicit example when the data is easier to read than its choices.
- **Witnesses:** draw each choice from the tape and start mutable state inside each trial. When testing reuse, draw the whole sequence in one trial. Return false on mismatches and use `t.show("name", value)` to include values in the final replay. A trap ends the test before the property can shrink it.
- **Seeded bugs:** `verify.breaks` runs the generator of a property against an implementation with a known bug and fails if the bug goes undetected.

## Property and differential tests

Cases count fresh trials. Reference decoders read one value, bit or byte at a time. Round trips check our own encoders, and corrupt inputs with a known defect must return the expected error. An arbitrary byte change may still give a legal page, so those cursor tests only require that reading it finishes without a trap.

| Code | Properties | Cases | Seeded bugs |
|---|---|---|---|
| Parquet RLE / bit-packed hybrid, definition levels (`pkg/parquet`) | Full decode, batched decode, skip and positional decode equal the reference at bit widths 0 to 32; varints of 1 to 11 bytes | 18,000 | Truncated run header, truncated run value, 32-bit load window, dropped partial group, unchecked maximum level |
| Dictionary predicates and aggregates (`pkg/parquet`) | Equality, set membership, code marking and 128-bit sums equal row-at-a-time evaluation | 17,000 | Unchecked dictionary bound |
| `DELTA_BINARY_PACKED`, `DELTA_LENGTH_BYTE_ARRAY`, `DELTA_BYTE_ARRAY`, `BYTE_STREAM_SPLIT` (`pkg/parquet`) | Values and end offset equal the reference | 5,500 | Missing 32-bit wraparound |
| ALP pages (`pkg/parquet`) | Floating-point bytes and exceptions agree with the bit-by-bit decoder | 2,000 | |
| Text filters (`pkg/parquet`) | Prefix comparisons, multiple ranges and clipped endpoints agree with comparisons of complete strings | 8,000 | |
| SIMD range filter and null spreading (`pkg/parquet`) | SIMD and scalar paths equal the reference | 4,000 | |
| Snappy, LZ4 raw blocks (`pkg/parquet`, `pkg/lz4`) | SIMD and scalar decoders equal the reference on arbitrary token streams; LZ4 compression round-trips | 18,500 | Overlapping match copied in one load, truncated offset, truncated length, match before the start of the block, unchecked output size, missing final literals |
| Zstandard frames (`pkg/zstd`) | Round trips and sequences of concatenated, damaged and intact frames in shared scratch space agree with `std.compress.zstd`. Another 7,515 checks use five libzstd frames and their variants | 800 | |
| Zstd, Gzip, LZ4 pages (`pkg/parquet`) | Round trip; a page whose size differs from its header is rejected | 800 | |
| Column cursors (`pkg/parquet`) | Any sequence of read, selective read, range filter, dictionary filter and skip over chunks of mixed encodings, codecs, page versions and null patterns equals the input rows. Arbitrary changes must never trap. Wrong row counts and out-of-file spans must give `InvalidPage` and `Truncated` respectively | 6,100 | Nulls read as values, skips that count values instead of rows, exclusive upper bound, filter that restores rows |
| String cursors (`pkg/parquet`) | Plain and delta-encoded strings agree with a list model. Arbitrary changes must never trap. Invalid lengths must give `Truncated` | 2,600 | |
| Size limits (`pkg/parquet`) | No valid file within the [documented maximums](parquet.md) is refused: pages at the maximum compression ratio of each codec, pages past 64 MiB and 16,777,216 values, dictionaries of 9 million values, a row group of 2³¹ − 1 rows, footers past 128 MiB, 65,536 columns and 65,536 metadata keys | 500 | |
| Roaring bitmaps (`pkg/bitmap`) | Construction, set algebra, range updates, rank, select and serialization equal a sorted list; decoding equals a reader written from [RoaringFormatSpec](https://github.com/RoaringBitmap/RoaringFormatSpec); unsorted arrays are rejected and adjacent runs merged at any position | 6,260 | Containers cut at 4,096 values, lost last container, rejected empty buckets, rejected adjacent runs |
| Deletion vectors (`pkg/tabular`) | Round trip, rejection of a sampled single-byte change and truncation, and ascending positions or an error for a changed bitmap with a valid checksum | 4,500 | |
| Row deletes (`pkg/scan`) | Selection masks, position merging and delete file pruning equal a list of rows; a scan of a file with 5 row groups returns the rows that are not deleted, with and without page indexes and split row groups | 16,750 | Whole words cleared, last word ignored |
| Position delete planning (`pkg/bitmap`, `pkg/scan`) | Clearing a selection mask by a bitmap, unions of partial bitmaps, and positions gathered by several workers with sequence numbers, partitions and deletion vectors equal a list | 860 | |
| Packed document lengths (`pkg/fts`) | Lengths round-trip across block boundaries and a sampled byte change fails the checksum | 200 | |
| Histograms and grouped distinct keys (`pkg/exec`) | Cutoffs equal a sorted prefix bound. Counts of distinct words agree with a list of pairs | 350 | |

### Production mutants

`verify.breaks` seeds bugs in the references. In a separate experiment ([#347](https://github.com/nicosuave/iceblood/pull/347), [#362](https://github.com/nicosuave/iceblood/pull/362)), 81 one-line mutants of the kernels, decoders and delete planning were run against the property tests of their package, without the other unit tests: wrong run lengths, short SIMD tails, dropped buckets, misplaced nulls, weakened bounds checks.

| Package | Mutants | Detected | Equivalent |
|---|---|---|---|
| `pkg/parquet` | 43 | 41 | 2 |
| `pkg/bitmap` | 20 | 19 | 1 |
| `pkg/lz4` | 7 | 7 | |
| `pkg/scan` | 11 | 11 | |

The equivalent mutants cannot change a result: a refill threshold that no bit width reaches, a load threshold that only selects the slower path, and a run count check that the cardinality check repeats. The first round left 16 other mutants undetected, in LZ4 copy length thresholds, match offsets just before the block, order checks of array and run containers, 10-byte varints, 64-bit first values of 32-bit delta columns, page row counts that contradict the offset index, selection windows that end or start next to the first position of a container, and merges of 16 partial bitmaps. The properties now generate these inputs.

## Wrong results without a reference

[`tests/oracles`](https://github.com/nicosuave/iceblood/tree/main/tests/oracles) applies the oracles of [SQLancer](https://github.com/sqlancer/sqlancer) to random databases and queries: ternary logic partitioning (TLP), NoREC, pivoted query synthesis (PQS) with an evaluator in Python, and differential plans over the planner's switches, a memory limit of 1 MB and a build with tiny limits. Six more compare `LIMIT` with the whole order, outer joins with the inner and the anti join, groups under `HAVING`, filters above and below windows, rewritten expressions, and `DISTINCT` and `GROUP BY` with what Python makes of their input. Tables have several files, position and equality deletes, deletion vectors, partitions and changed columns.

| Found | Effect |
|---|---|
| `concat` and `concat_ws` counted as null for a null argument | Outer joins became inner joins and lost rows |
| `UNION ALL` branches over joins that deliver only constants | A branch returned the rows of another |
| One column under two names among the keys | Groups of `GROUP BY` and `DISTINCT` got mixed up |
| Constants of type REAL compared by their bits | `'-2.25'::real <= '-inf'::real` was true |
| `sum(strlen(s))` beside `sum(length(s))` in one scan | Both counted bytes, or both characters |
| A join condition that folds to an equality within one table, `CASE WHEN true THEN b.x = b.y ELSE a.z > 2 END` | The condition didn't filter |
| Filters on a TIME column cast to VARCHAR | Overflow trap |
| Correlated subqueries over DECIMAL, `NOT IN` over a query with a correlated subquery, `ORDER BY .. LIMIT` over a join with a repeated column | Internal error |

### Wrong rewrites

The historical run below built the engine with one wrong rewrite or operator at a time and ran three rounds of 20 databases with 100 queries each. The unchanged engine passed the same rounds first.

[`tests/oracles/mutants.py`](../tests/oracles/README.md#do-they-find-anything) now defaults to 12 databases per round and counts only wrong query answers as detections. The earlier runner also accepted crashes and hangs. Use `--paired` to compare random and profile-guided scheduling on the same seeds and builds.

| Kind of wrong rewrite | Built | Found in 3 rounds |
|---|---|---|
| Null semantics of functions, `OR`, `NOT IN`, join keys and null counts | 6 | 6 |
| Outer, anti and full joins | 6 | 6 |
| Filters moved below `LIMIT`, windows and grouping sets, or drawn from an `OR` | 6 | 5 |
| `EXISTS`, `DISTINCT` and `CASE` removed or folded | 4 | 4 |
| Skipped pages and row groups, bounds of `IN` lists | 3 | 3 |
| Ties at a top-N limit, repeated keys, joins below a `UNION ALL` | 3 | 1 |
| **Total** | **28** | **25** |

21 are found in the first round. With ten rounds, 20,000 queries, the filter moved below `LIMIT` and the repeated key are found as well, both in the seventh. The last one, confusing the joins under a `UNION ALL`, escaped all ten rounds. The `unionjoins` oracle now checks each constant branch against its own join cardinality in Python. The counts above predate this generator. The generators were extended after earlier counts, which had missed up to 8 of 17, so these mutants no longer say how many unknown bugs the oracles would miss.

### SQLite's sqllogictest corpus

`tests/logic/sqlite.sh` runs the 622 files of SQLite's [sqllogictest](https://sqlite.org/sqllogictest/doc/trunk/about.wiki), with DuckDB's records where a file distinguishes systems.

| Class | Records |
|---|---|
| Passed | 5,921,395 |
| Wrong result | 0 |
| Refused with an error | 971 |
| Unsupported: `CREATE INDEX` and other index statements | 17,314 |
| Blocked by an earlier refusal | 33 |
| No answer in 20 s | 1 |
| Not run by the runner | 1 |
| Skipped: records for other systems | 1,480,999 |

Of the errors, 874 are columns that are neither grouped nor aggregated, which DuckDB refuses as well, and 48 are joins of more than 60 tables, which iceblood doesn't support. The rest are integer overflows and SQLite syntax such as `IN ()` and `INSERT OR REPLACE`. The record without an answer drops a table with 13 GB of metadata after thousands of single-row deletes.

## Same rows, other layouts

`tests/sql-compare/layouts.py` writes the same random rows in ten layouts and requires every query to give over each what DuckDB gives for them: Parquet files of three writers with all encodings, dictionaries that overflow in the middle of a chunk, pages of a few rows, page indexes, and bounds that are cut short or missing, read from disk and by HTTP ranges; and Iceberg tables that reached these rows by inserts, position and equality deletes, `UPDATE`, `MERGE`, `add_files`, partitions that change, column changes, defaults, sort orders, text indexes, two writers at once, files listed twice, and compaction beside another writer, with data files of Parquet, ORC, and Avro. The types include the ends of `DATE` and `TIMESTAMP`, nanoseconds, `VARIANT`, and `GEOMETRY`. Queries about the order of rows run over files only. In December 2026 the comparison with DuckDB found one wrong answer, joins on close `BIGINT` keys past 2^57, now fixed; the next 110,000 comparisons over 200 tables found no difference. Run on older commits, the script finds the faults that were fixed since in the order of `LIMIT`, equality deletes, shared scans, row ids of concurrent transactions, compaction, partitions with NaN, and at the edges of types. CI runs six tables.

## Fuzzing

`apps/fuzz` mutates files, table metadata, SQL, notebooks, requests and answers with [libFuzzer](https://llvm.org/docs/LibFuzzer.html), guided by the coverage of the whole engine. An input must be read or refused: a trap, a crash, over 10 s or over 2.5 GB is a failure. The coverage-guided campaigns run by hand. Compare runs `blood test apps/fuzz` to replay late and repeated commits of single-table inserts and two-table transactions against the simulated catalog. [Targets, seeds and commands](../apps/fuzz/README.md).

| Targets | Input |
|---|---|
| `parquet`, `table_parquet`, `table_orc`, `table_avro` | Data files, by path and as part of an Iceberg table |
| `position_deletes`, `equality_deletes`, `vector` | Delete files and deletion vectors |
| `one_manifest`, `list_of_manifests`, `table_metadata` | Iceberg metadata |
| `sql_text`, `sql_run` | Parser alone; statements run over a table |
| `accents_text`, `accents_run` | Statements with multi-byte characters at each token |
| `catalog` | Answers of a REST catalog |
| `changes` | Metadata and delete files of tables that are changed, maintained and dropped |
| `ducklake`, `duckdb`, `ducklake_rows`, `mysql_rows` | DuckLake catalogs in SQLite and DuckDB files with their logs, in PostgreSQL and in MySQL |
| `encrypted` | Footers, page headers and pages of encrypted Parquet files, before their encryption |
| `postgres`, `mysql` | What a PostgreSQL or MySQL server sends |
| `geo`, `collation` | GeoParquet metadata; language tags and the sort keys of texts |
| `csv`, `json`, `arrow`, `arrow_read`, `http` | Text files, Arrow IPC streams (`arrow`, `exec.ArrowReader`), HTTP request heads |
| `mcp`, `edits`, `tokens`, `notebook` | MCP messages, edits of notebooks, access tokens, notebook files |
| `pgwire`, `flight` | PostgreSQL's messages and values, HTTP/2 and the messages of Arrow Flight SQL |
| `answers`, `adbc` | What a REST catalog, S3, or an iceblood server sends to the engine or ADBC driver: cut, late, mislabeled, or malformed answers |
| `commits` | Simulated catalog and object-store failures across two concurrent sessions mutating two tables |
| `copies` | Parquet, JSON and CSV files written to Parquet and to an Iceberg table, which must give back the same rows |
| `snappy`, `lz4`, `zstd` | Compressed blocks, against a second decoder |

Races between workers are looked for with ThreadSanitizer under the CLI, over the [query shapes](../tests/shapes/README.md) and the random checks of `tests/quick.sh`.

## Proofs

[`tests/proofs`](https://github.com/nicosuave/iceblood/tree/main/tests/proofs) proves properties for all inputs rather than for samples, with the SMT solver [Z3](https://github.com/Z3Prover/z3). *Proved* means for every value within the types' limits. *Bounded* means for every value, but only up to the given size. Everything else rests on the tests above and below.

### Pruning, sort keys and ranges

A theorem is a Blood function that calls the production code and returns whether a property holds. The package is compiled to LLVM IR, which is executed symbolically, and Z3 shows that the function returns true and never traps, whatever its arguments. A counterexample is replayed on the compiled program.

Pruning is sound if a file, manifest or partition that holds a row matching the filter is never skipped. The converse for `all_match`: rows are only counted from metadata if every value within the bounds matches.

| Rule (`pkg/tabular`) | Status | Domain |
|---|---|---|
| Integer, decimal (up to 64 bits), date and timestamp bounds against ranges and `IN` lists; null counts | Proved | All 64-bit values, bounds and null counts. `IN` lists of 3 values, bitmaps of 128 values |
| Same bounds proving that all rows match | Proved | All 64-bit values and bounds. `IN` lists of 2 values, bitmaps of 64 values with bounds up to 2 apart |
| `truncate(w)` of integers | Proved | All values and widths, ranges and lists of 2 values, wraparound at the type's minimum, files older than a change from `int` to `long` |
| `year`, `month`, `day`, `hour` | Proved | All 64-bit values of dates and timestamps, ranges and lists of 2 values, values that old writers rounded up. Month arithmetic is checked on each of the 146,097 days of the calendar's cycle |
| `bucket(n)` | Proved | The hash equals 32-bit Murmur3 of the specified bytes for all 64-bit integers and decimals. Lists of 2 values, all `n` |
| `float` and `double` bounds | Proved | All bit patterns, including NaN, infinities and both zeros |
| Text bounds, ranges and equality | Bounded | Texts up to 3 bytes for equality and 2 bytes for ranges |
| Text order keys (first 8 bytes) | Bounded | All pairs of texts up to 4 bytes, and texts that share a prefix of 8 bytes |
| `truncate(w)` of text, `OR` across columns, decimals over 64 bits, UUID and binary bounds | Not proved | Unit and random tests |

A row group or page that holds a matching row is never skipped, and one whose filter is left out because statistics prove it holds has no other rows. The statistics are assumed to be true, except for what some writers are known to get wrong.

| Rule (`pkg/scan`, `pkg/parquet`) | Status | Domain |
|---|---|---|
| Row group statistics and column indexes of integers against ranges with or without `OR .. IS NULL` | Proved | All values and bounds, signed and unsigned (also in files that ordered them as signed), missing statistics, null counts of writers that undercount |
| Row group statistics of doubles, NaN included | Proved | All bit patterns, files that count NaN and files that don't |
| Statistics proving that all rows match, constant columns | Proved | All values and bounds, ranges with one value left out |
| Row group statistics against sets of integers, such as the keys of a join | Bounded | Any values: bitmaps of 128 bits, lists of 3 |
| Bounds of decimals in fixed-length byte arrays | Proved | All values of 1 to 16 bytes |
| Text bounds against `IN` lists | Bounded | Lists of 2 texts up to 2 bytes, bounds of 1 and 2 bytes |
| Clearing and testing the rows of a page | Bounded | Any page within 192 rows |
| Bloom filters have what was added | Bounded | All hashes. In files: filters of up to 2^22 blocks, 2 values in a block. Of join keys: 2 keys in 8 blocks |
| Row groups skipped by their dictionary, rows kept by its codes | Bounded | From the bytes of an uncompressed chunk on. Dictionaries of 2 values. 64-bit integers: any values, ranges with or without a value left out, sets of 128 bits, 8 rows. Texts: up to 2 bytes, lists of 2; only the decision to skip |
| Page bounds of doubles, dictionaries of other types, nulls in dictionary pages, reading several pages together, columns in lists, statistics of converted timestamps and decimals | Not proved | Property tests above and random tests |

Deletes drop a row exactly if the format says so.

| Rule (`pkg/keyset`, `pkg/bitmap`) | Status | Domain |
|---|---|---|
| Equality deletes: a row is dropped if and only if a delete with its key, nulls equal to nulls, has a greater sequence number | Bounded | Any sequence numbers. 2 keys of one column up to 7 apart in arrays (15 apart where all deletes are newer, or where a key is added to a kept set), 2 keys of two columns in hash tables with any hashes |
| Row groups spared the look have no deleted key | Bounded | Any values and nulls, 2 keys |
| Positions and deletion vectors clear the bits of the deleted rows and no others | Bounded | Batches of up to 128 rows across the edges of a container, one container in each of 2 places, lists of 3 positions, 2 runs of any length. Bitset containers aren't proved |
| Which delete files apply to a data file (partition, path, sequence number), Bloom filters over many deleted keys, tables filled by several workers | Not proved | Property tests and [`tests/writes`](https://github.com/nicosuave/iceblood/tree/main/tests/writes) |

Sorting, partitioned runs on disk and the bar of `ORDER BY .. LIMIT` compare words that stand for keys. A row is lost or misplaced if the words order differently.

| Rule (`pkg/exec`) | Status | Domain |
|---|---|---|
| Order of doubles, NaN last and one zero | Proved | All bit patterns |
| Sort key to words, `ASC` and `DESC`, `NULLS FIRST` and `LAST` | Proved | All pairs of 64-bit values and doubles within any bounds, also when values and nulls need more than 64 bits |
| The same for 128-bit values | Proved | All pairs, in four theorems. When a sample says that the first word doesn't tell values apart, ranks are made by comparison, which isn't proved |
| Keys that share a word, first word above the row number, marks between groups | Proved | All values, widths and up to 2^32 rows, 2 words |
| Word by which spilled rows are partitioned | Proved | All pairs of 64-bit, 128-bit values and doubles never swap places. Texts are bounded: up to 9 bytes |
| Partitions of a run and ranges of a sorted table on disk | Bounded | Every word is in exactly one range and ranges go up: 6 bounds, 4 stretches |
| Stretches that a range reads or takes whole | Proved | All bounds and words |
| Shared bar of `ORDER BY .. LIMIT` | Bounded | At least `LIMIT` rows are at or below it and it never rises: 3 histogram buckets told in 2 steps |
| Addition, subtraction, negation, narrowing and overflow of 128-bit numbers | Proved | All values |
| 128-bit multiplication and division, radix sort, ranks of texts, windows, exchange between workers | Not proved | Unit, property and random tests |

| Rule for joins and aggregation (`pkg/exec`) | Status | Domain |
|---|---|---|
| `SUM` of 64-bit integers is exact in 128 bits | Proved by induction over batches | Any number of batches of 2 rows, all values and nulls, 1 and 2 groups. Overflow of 128 bits isn't covered |
| `MIN` and `MAX` of integers and doubles by group, with nulls | Bounded | 3 rows of any values, the loops for one, few and more than 64 groups |
| The loops that add 64-bit integers by group | Bounded | 6 rows of any values, the loops for one, up to 64 and more groups |
| A join's build side lists each key's rows once and in order | Bounded | 4 rows, 3 keys |
| `ASOF` joins find the nearest row, below or above, equal or not | Bounded | Up to 4 rows of a key, any values |
| Keys of several columns packed into a word | Proved | 2 columns of any values, bases and widths up to 63 bits together: rows have the same word if and only if they have the same key, nulls equal to nulls |
| Hash of a packed key, by which alone packed keys are compared | Proved | It can be undone, so different words have different hashes |
| `GROUP BY`: equal keys get one group, different keys never do | Bounded | 3 rows in 1 or 2 batches after an empty table. Hash table: any values, 1 and 2 columns, at most one null in a row of two, 8 places, any hash function. Array: 1 column within 4 values anywhere, 2 columns of 2 values each |
| The same for ascending, consecutive and partly sorted keys, which need no table | Bounded | Any values. Up to 2 groups, then 3 rows (2 where only one of two columns is sorted) |
| The same for runs of equal keys | Bounded | 4 rows, 2 columns, any values |
| Frozen tables find earlier groups, and never mix different keys | Bounded | 1 earlier group, 3 rows, 2 of the 4,096 places for recent keys |
| A join's probe finds the key that equals its own, and no other | Bounded | 2 keys of 1 and 2 columns with any nulls, `=` and `IS NOT DISTINCT FROM`. Hash table, array, packed hashes and bitmap; the last three with 1 column |
| Building a join's hash table by ranges | Bounded | 3 rows, 2 ranges of 4 places, any hashes. The two steps that fill the table, not the function that runs them on several threads |
| Aggregates that share a scan get all that each reads of a column | Checked | All combinations for up to 4 pipelines of what `serve_too` reconciles for a column |
| Groupings share a scan only if neither drops rows, stops early or reads a common column another way | Checked | All pairs of 27 ways to read a column and of 18 things asked of the rows (ranges, sets, row groups, deleted rows, nested types, ..). Sieves, text search and vector search aren't among them |
| A hash table that grows keeps all keys apart | Bounded | 2 keys and 2 more rows of any values and any hashes, 4 places growing to 8. Checked: all patterns of 8 keys in all divisions into batches, tables from 8 places on |
| Joins: inner, left, semi, anti, `IN`, `NOT IN` and build rows without a match | Checked | The whole operator, compiled with small limits, against a nested loop. All tables of up to 3 by 4 rows with NULL or one of 3 keys, near and far apart, as array and as hash table. With `<`, `<>`, a second key or a condition on one side: up to 2 by 2 rows, any of which has NULLs |
| Joins and groupings that spill, groups merged from two workers | Checked | The same for joins with 2,000 bytes of memory. Groupings of up to 6 values by two columns with `count`, `sum` and `min` |
| `AVG` and sums of doubles, distinct aggregates | Not proved | Unit, property and random tests |

*Checked* means that the compiled code ran on every case of the domain. As joins and groupings ask of keys only whether they are equal, three keys and NULL stand for all in tables this small.

The proofs hold for the IR after LLVM's `-O1`, not for the machine code. They assume that the allocator returns fresh memory and that Z3 and the symbolic executor (`symbolic.py`) are right.

### Planner rewrites of filters

Translation validation: `plans.py` proves the planner's output right for each of a set of conditions, not the planner for all conditions. The engine's binder and optimizer plan the condition, and Z3 shows against an independent semantics of SQL that for every row, NULL and NaN included,

1. the bound filter means what the SQL text says and fails only where SQL does,
2. what the scan applies together with what remains keeps the same rows and adds no error,
3. no row that is kept is outside of what files, row groups and pages are skipped by,
4. constant folding after a column is replaced by a constant, as parameters and joins do, gives what the condition gave for rows with that value.

| Rule (`pkg/engine`) | Status | Domain |
|---|---|---|
| Comparisons, `BETWEEN`, `IN`, `IS [NOT] DISTINCT FROM`, `IS NULL`, `IS TRUE`, `LIKE 'prefix%'` | Proved for each shape | About 8,200 conditions over integers, decimals, doubles, dates, timestamps, texts and booleans, constants at and beyond the types' limits |
| `AND`, `OR`, `NOT`, `CASE`, `COALESCE` over them: constant folding, three-valued logic, ranges and lists taken from `OR`, common conditions | Sampled shapes, each proved | 16,000 random combinations per seed |
| Integer and decimal `+ - * // %`, unary minus and `abs` in comparisons, overflow | Proved for each shape | Constants on one side, sums of two columns |
| Casts between dates and timestamps, to wider integers and decimals | Proved for each shape | |
| Other `LIKE` patterns, collations, casts to and from doubles and texts, arithmetic of doubles, functions of dates and texts | Not proved | Random queries compared with DuckDB |
| Bounds that `HAVING` hands to a grouping (`keeping`) | Proved | A theorem of `prove.py`: two comparisons with any 64-bit constants never drop a group that passes both |
| A count of distinct texts made in two halves passes no such bound on to a half (`in_halves`) | Checked | Counts up to 3, bounds up to 6. Whole queries over small tables don't reach the code that such a bound misled |
| Equalities that folding brings up beside a join, also `x = x` (`push_equal`) | Checked | Three tables of two columns, two equalities (three where the first is within a table), all values out of NULL and two others |
| Rewrites of joins, subqueries and aggregates | Checked for each query | See below |
| Windows, sorts and limits, in memory and on disk | Checked for each query | See below |
| `COPY`, `CREATE TABLE AS`, `INSERT ... SELECT` | Checked for each statement | See below |

### Whole queries over all small tables

`small.py` runs the engine from the SQL text to the rows, over Parquet files, on every table within a bound, and compares each bag of rows with SQLite's. For a given query that is exhaustive: no table of that size has a wrong answer. It doesn't cover larger tables or other queries. A second build has the limits of `tests/sql-compare/tiny.sh`, by which small tables take the ways of large ones, and lower ones where these are still above four rows: two groups are enough for a merge in partitions, for example.

In a third build tables of two rows spill: a stretch on disk has two rows, a table is split by key into two pieces, and operators may hold 100 or 400 bytes. Windows then go through a partition range by range, carry rows from one range to the next, and sorts merge ranges of the first key.

| Queries | Number | Tables |
|---|---|---|
| Joins of all kinds with 9 conditions and 12 filters over them, aggregates over joins, `[NOT] EXISTS`, `[NOT] IN`, correlated scalar subqueries | 638 | All pairs of tables of up to 2 rows, values NULL, 0 and 1 |
| `CASE` in a join condition, `WHERE` or `EXISTS`, whose condition is a constant, a subquery or a column | 1,152 | Up to 1 and 2 rows |
| `HAVING` and filters over 16 aggregates, alone, against each other, and joined by the aggregate | 972 | Up to 3 rows; texts of 0, 2, 3 and more than 8 bytes |
| Pairs of aggregates that may share a scan, under `UNION ALL`, joins and scalar subqueries, with equal and different filters | 3,234 | Up to 2 rows, the same texts |
| Window calls of 21 kinds with 12 frames, 5 partitions and orders, alone, in pairs and below filters; ranks and aggregates over ties, `GROUPS` and `EXCLUDE GROUP` | 2,140 | Up to 4 rows, in one of two partitions with one of three texts each, in an order in the file that varies; over ties up to 4 rows of NULL, 0 and 1 |
| `ORDER BY` with `NULLS FIRST` and `LAST`, `LIMIT` and `OFFSET`, over tables, groupings, joins and unions and in subqueries; the first rows of each partition | 728 | Up to 2, 3 and 4 rows. The order of rows counts |
| `COPY`, `CREATE TABLE AS` and `INSERT ... SELECT` of windows, sorts and groupings, then the rows of the file or table | 904 | Up to 3 rows, and up to 4 for a third |
| `ROLLUP`, `CUBE` and `GROUPING SETS` by columns of either side of 9 joins, with `GROUPING`, `HAVING`, `DISTINCT` and `FILTER` | 744 | Up to 2 rows, one row against up to 3, and up to 3 for single tables |
| `UPDATE`, `DELETE` and `MERGE` with 0 to 7 `WHEN` branches, 10 `ON` conditions and sources that repeat keys, some with `RETURNING`: what the table holds within a transaction, and after `ROLLBACK` | 1,153 | Tables of up to 2 rows and sources of up to 1, and the other way round, some of up to 2 each; up to 3 rows for statements over one table |
| Two or three of these and `INSERT`, in a transaction that is rolled back, committed at once, or committed one by one, with a compaction in between | 484 | The same |
| Chains of two and three joins of all kinds, also over subqueries, below aggregates, `[NOT] EXISTS` and `[NOT] IN` | 3,794 | Up to 1, 2 and 3 rows each |
| Queries for the planner's rewrites: early and shared grouping, `CASE` sums pivoted, keys computed late, joins after `LIMIT`, first rows of each group, several aggregates in one scan, repeated subqueries | 3,233 | Up to 2 and 3 rows |
| The queries above over numbers, except those that cast, make texts, divide or have frames of a distance, over `REAL` and `DOUBLE` with NaN, infinity and negative zero, each second with NaN as its constant | 5,485 | Up to 1 and 2 rows of NULL, 0 and NaN; single tables up to 3 rows, with infinity too |
| NaN and infinities of both signs in conditions, scan filters, `IN`, `BETWEEN`, `LIMIT`, sums, averages, `DISTINCT`, windows and functions | 856 | Up to 3 rows, for windows 2 |
| Quantiles, approximate and distinct counts, frames over many rows, with `EXCLUDE`, lists of constants, texts made of few values, joins of three and four tables, and several groupings and totals of one table that share a scan, joined by equalities that only follow from others, beside `EXISTS` and `IN` | 1,861 | Up to 3 rows and pairs of up to 2 and 3 |
| `ORDER BY`, `LIMIT`, `MIN`, `MAX`, windows and joins over tables whose declared order may replace the sort | 1,700 | Up to 3 rows in two files, in three orders; up to 2 rows in files that overlap and have position deletes, also with NaN |

That makes 29,078 queries. `ONLY` in `small.py` says which build gets which: the first all but grouping sets, chains and the queries for rewrites and for a second algorithm, the second the grouping sets and the first four rows, the third, which spills, all but chains, rewrites, second algorithms, `REAL` columns and declared orders with 400 bytes, and windows, `ORDER BY` and `COPY` with 100 bytes too.

SQLite has no NaN. DuckDB and iceblood define it as equal to itself and above all other numbers, so in comparisons, joins, groupings and orders any number above the others stands for it, and SQLite is given such a number. That is no longer true once something is calculated: sums, averages and `+`, `-` go through functions of `small.py` that turn the stand-ins into NaN and infinity and calculate as IEEE 754 says.

Three builds are for joins. They set every size at which a join changes its way to 1, 2 and 3: pairs tested and handed on at a time, pairs from which a batch is put off or split among workers, rows of a row group and of a batch, partitions, and how keys are looked up. The build fails if a size in these files is neither changed nor explained. Joins and chains run on them: 15.3 million answers.

Two more builds are for the planner. Every threshold by which it takes or leaves a rewrite is set so that it takes each one that is allowed, and about 80 sizes in groupings, windows, first rows and the scanner are at their least. About 60 more decide between two algorithms that must agree, such as a direct table or a hash table for groups, a bitmap or a search for `IN`, exact or sketched counts, a sampled or a full selection for quantiles, a left join streamed or built, dynamic programming or greedy join order: one build takes the one, the other the other. The rewrites, NaN, second algorithms, declared orders, `HAVING`, shared scans, windows, `ORDER BY` and grouping sets run on both. The sort is only left out for files that declare their order. Those that iceblood writes don't, so these two builds take the table's order for theirs. The queries for the rewrites, and chains, also ran on the build that spills, over a sample of tables. Of 897 numeric constants in planner, executor and scanner, 342 are changed by some build. `small.py --sizes` prints the others: encodings, byte sizes and network costs, caps above which the plan stays as written, and those of the text and vector indexes, of approximate quantiles, whose answer may differ, and of bins that need thousands of values.

Not reached by these tables: the counted bins and sketches that need thousands of values, the text index, dictionaries that overflow, and memory limits other than the two above. `BIGINT` sums that are pivoted aren't covered either, as the planner leaves them alone.

SQLite has no `MERGE` and no grouping sets. `changes.py` therefore states what each statement means as a query over the table before it: the pairs that `ON` holds for, the rows of either side without one, and the first branch that fits each. A `MERGE` that updates a row twice must fail and change nothing. `GROUPING SETS` are a `UNION ALL` of groupings.

The changed tables have one file, two files with earlier position deletes (format version 2) or a deletion vector (version 3), or partitions, between which updates move rows. In version 3 every row that was there before must keep its `_row_id`. `COUNT(*)` from the metadata and counts that skip partitions must agree with the rows, and once a statement is rolled back or its table dropped, no file may be left over.

### Commits

`commits.py` proves the commit protocol of REST catalogs by induction, without bounds: any number of snapshots, retries, requests that arrive late or never, and other writers that commit, roll back, expire snapshots or write to branches. The model below covers the same protocol within bounds and is replayed on real metadata.

| Property | Status |
|---|---|
| No snapshot refers to a removed file | Proved |
| No change is committed twice | Proved |
| A reported success was committed, a reported failure wasn't and won't be | Proved |
| `standing` depends on nothing but the features of the metadata that the proof tells apart (256 kinds) | Not proved |
| `verdict` over the tables of a transaction | Bounded: up to 3 tables, committed together |

The decisions of the client are the answers of `standing`, `verdict` and `must_look` in `pkg/ledger/settle.blood`, run on each kind of metadata. The catalog is assumed to apply a request at once or not at all, to check its requirements, to refuse a sequence number that isn't new and not to lie.

### Seeded bugs and findings

`--breaks` puts bugs into the production code, one at a time: 31 in pruning, 8 in deletes, 18 in sorting and spilling, 55 in joins, expressions and aggregation, 11 in windows and `ORDER BY`, 7 in row changes, 3 in grouping sets, 35 in the planner and 6 in commits. All 174 are detected. Eight of them were real: groups of a `ROLLUP` over a join that were merged under wrong keys, rows that moved while windows on disk carried them from range to range, so that `COPY` and `INSERT` duplicated some and lost others, an `EXISTS` that saw only a part of its matches when workers shared a join after it, a join whose ranges were overwritten by the next one, `ELSE` values lost when `CASE` sums are pivoted, two ways to remove a spilled file that another part of the query still reads, and the one below.

The proofs found one bug: an `IN` list with a value within `w` of the minimum of `BIGINT` skipped the partition of that value under `truncate(w)` with `w` a power of two. Stating the theorems about row groups uncovered another: `x = 5 OR x IS NULL` skipped rows with NULL in files whose writer undercounts nulls (parquet-mr before 1.10, parquet-cpp before 1.3). The build that spills found a third: a partition that fits in memory, but not with what its window calls make, was split by the same keys until the stack was full.

## Commits and maintenance

`verify.spec` explores every reachable state of a model within its bounds. `conform` then replays every transition on the code itself. The header of each file defines its properties and assumptions.

| Code | Model | Properties | Bounds | Seeded bugs |
|---|---|---|---|---|
| Commits to a REST catalog (`pkg/ledger/settle.blood`) | `commit_model_tests.blood`: one appending client; requests and responses are lost, delayed or granted late; other writers append, write to a branch, roll back and expire snapshots | No referenced file is deleted; rows are appended at most once; a reported success or failure is correct | 3 attempts of 3 requests, 4 changes by others: 1,003,610 states. Conformance on real table metadata: 2 attempts of 2 requests, 2 changes | Moved branch, missing snapshot, late conflict or lost response taken for a failure; lost response taken for a success; files deleted in doubt |
| Maintenance through a REST catalog (`pkg/ledger/history.blood`, `expire.blood`) | `upkeep_model_tests.blood`: two cherry-picks, an expiry, a compaction, a row delete, an append and a rollback | No referenced file is deleted; every snapshot has the rows of the serial order of commits; a snapshot is picked at most once | One of each statement, 403,057 states. Conformance on real table metadata without the compaction and the delete, 2,310 states | Pick retried blindly, pick of an expired snapshot, restored rows ignored, new deletes ignored, expiry after a branch moved, shared files deleted |
| Commits to a table directory (`pkg/engine`, `pkg/ledger`) | `interleave_tests.blood`: no model, runs one SQL statement inside another on the real engine, before each metadata operation and each file removal | Row contents and reported results equal those of a serial order; no referenced file is deleted | 2 statements, 1 context switch; `INSERT`, `DELETE`, `UPDATE`, `rewrite_data_files`, `rewrite_position_delete_files`, `rewrite_manifests`, `expire_snapshots`, `rollback_to_snapshot`, `cherrypick_snapshot`. A third of the pairs by default, a ninth on Windows, all with `ICEBLOOD_TEST_ALL=1` | |

## Concurrency protocols

A model lists the states of a protocol and its atomic steps. `explore` visits every state within the bounds and checks the invariants and the absence of deadlocks; `liveness` checks that every fair execution terminates. Models are in `*_model_tests.blood` beside the code they describe.

| Protocol | Properties | Bounds | Tie to the code | Seeded bugs |
|---|---|---|---|---|
| Fetch claims in the memory shared by a server's engines (`pkg/objstore/disk.blood`) | Deadlock freedom, at most one fetch of a range in flight, no claim outlives its query, termination | 3 processes, 3 ranges, 2 passes per unit, 1 crash, 1 early end (388,519 states) | Every transition of 2 processes and 2 ranges replayed on `Cache` instances sharing a directory | Claim held until the unit is done, claim left by an ended query, ignored claims, bytes not stored |
| Reads and writes of that memory (`pkg/objstore/cache.blood`) | Linearizability of `Cache.look` and `Cache.publish`, and the bytes returned | 5 histories, each of 4 threads and 4,000 calls on 100 ranges, without eviction (sampled) | Histories recorded from the implementation | Miss after a completed hit |
| Scan scheduler: jobs, memory budget, early ends and failures over one or two concurrent scans (`next_job`, `finish`, `give_up`, `due` in `pkg/scan/sched.blood`) | Deadlock freedom, termination, exact counts of open units, footers, requests and memory, no lost unit, a failure ends all scans, a full sink ends its scan without failing the query | 2 workers, 2 reads of memory, 1 or 2 scans, up to 2 files of 2 units, 1 failure, 1 split unit, 1 read on the side that starts in flight or landed; up to 295,896 states per configuration | The model calls these functions for every transition under a scan's lock | Worker with a full sink leaves without ending the scan, memory of other scans ignored, file bounds hold back the only work left, failure noted in one scan, memory not returned, a loop that counts as idle while a read on the side has landed but isn't in the cache, no worker at the loop that has such a read |
| Row groups from the workers to the Parquet writer (`pkg/exec/outlet.blood`) | Deadlock freedom, order, no lost row group, bounded queue, also when an encoder or the writer fails | 3 workers, 5 row groups, queue of 1 or 2, 1 failure on each side (61,573 states) | The model calls `Outlet.put` and `Outlet.next` for every transition of the queue | Writer leaves after a failure, row groups sent in completion order, no end after a failure |
| Ordered output across branches (`pkg/exec/ordered_model_tests.blood`) | Watermarks never pass unsent groups. Restart discards waiting rows and reaches both lanes. Group and byte permits balance including at end of input | All 24 completion orders of 2 groups per branch, 2 branches, 2 lanes, 1 restart, encoder failure at each step or no failure | Drives `scan.Settled`, the production line and queue. Separate unequal-byte test fills both budgets | |
| Tables moved between memory and disk (`pkg/exec/spill.blood`) | Rows, shared strings and files survive `evict`, `load`, `settle`, `stack`, `empty`, `discard` and `piece`; `settle` evicts all but the tables to keep | Every sequence of up to 4 of 11 moves over 3 tables that share rows or a dictionary (16,104 sequences) | Runs the implementation on an in-memory file system | Shared dictionary freed, strings kept after eviction, kept table evicted through its alias |
| Schemas that `expire_snapshots` with `clean_expired_metadata` forgets (`idle_schemas` in `pkg/ledger/expire.blood`) | The current schema, the schemas of all snapshots and the types of all columns named by live equality deletes stay known | 4 columns, 3 snapshots; columns are added, dropped and deleted by, rows appended, deletes compacted (89,958 states) | The step calls the function on JSON schemas | Schemas of equality deletes overlooked |
| Connections that a pool's loops lend each other (`pkg/objstore/borrow.blood`) | The pool's counts equal the sums over its loops, a loop never waits for its own share, a throttled one doesn't borrow, loans stay within three quarters of the connections and what is unused | 2 loops with 8 connections, 1 with 16, throttled at any point (138,337 states) | Runs `borrow` and `settle_flying` on a real pool; the start of a read is modeled | Loans to a throttled loop, no limit on loans, a count not given back, half of all instead of half of the unused |
| Limit on bulk requests shared by a pool's loops (`pkg/objstore/gate.blood`) | The shared weight and byte count equal the sums over the loops, a loop with nothing in flight can always start one read, a loop whose worker left holds nothing, deadlock freedom | 3 loops of 3 reads, 1 retry each, a limit that drops from 2 connections to 1 (100,602 states). Also 2 loops with 2 reads each of different weights, with partial retries | Calls `let_in` and the accounting transition of `tell_gate` and `leave_gate` | Weight kept by an idle loop, no request beyond the limit, a request counted twice, a resumed range charged in full |
| Search for that limit (`step_gate`, `judge`) | The limit stays within its bounds and ends at 75% or more of the best rate that the link has at any limit, also within 30 s after the link changed. With whole requests of 1 and 4 MiB, also when workers fetch the bytes only every 40 ms, 70% within a minute | Simulation: 216 links (rate of a connection and of the link, loss of rate past a number of connections, round trip), 3 numbers of workers, 1 change; whole requests on 12 of them | Runs the implementation against a modeled link without noise | Probes upwards only |
| Sleep and wake-up of workers without requests (`pkg/objstore/crew.blood`) | No lost wake-up, only workers without a job count as asleep, deadlock freedom | 3 sleepers, 3 offers of 1 or 2 jobs (16,709 states), sequentially consistent | The model calls `lie_down`, `get_up`, `sleep` and `wake_some`; the loop around them is modeled | Counted as asleep during a job, no second look, woken before the offer |
| Pages decompressed for another worker's row group (`pkg/pages/ahead.blood`) | A page is decompressed once and only while a reader wants it, readers get its bytes, withdrawn offers leave nothing behind, also when withdrawn during decompression | Every sequence of up to 5 operations, 2 readers of the same 2 pages (49,211 sequences) | Runs the implementation, on one thread | Bytes or pages kept after a withdrawal, page stored twice, page stored for nobody |
| Decompressed pages and their limit (`pkg/pages/pages.blood`) | Counted bytes equal the bytes held and those let in, every page can be found, and no more than the limit is held once no page is on its way | Every sequence of up to 5 steps of 2 workers with 2 pages and a thread that changes the limit (8,315 sequences) | Runs the implementation, one critical section a step | Limit not checked when a page lands, bytes not counted or not returned, place lost |
| Byte ranges of files (`pkg/objstore/cache.blood`) | Counted bytes equal the bytes held and stay within the limit, every buffer can be found and evicted, lookups return the file's bytes | Every sequence of up to 5 of 10 operations on 2 files (111,111 sequences) | Runs the implementation, on one thread | Bytes of a dropped buffer still counted, buffer missing from the eviction order, place lost |
| Both caches under the memory governor (`Pool.squeeze`, `Pool.paged`) | Together they hold at most what the governor allows after each sample; an engine keeps no ranges beside the memory that engines share | Every sequence of up to 6 of 6 operations, with and without shared memory (111,974 sequences) | Runs the implementation, on one thread | Ranges kept by an engine, page limit left as it was, limit ignored when a file opens |
| Streamed Arrow result flow and spill (`pkg/exec/flow.blood`, `flow_model_tests.blood`) | Bounded in-memory queue, clean spill to disk with write-failure handling, and prompt shutdown when readers leave | 2 Arrow readers, 4 batches, room for 2, 1 spill failure, reader departure at any step | Each step runs the corresponding critical section of `Flow` | |

> [!NOTE]
> Results hold within these bounds and at the granularity of the modelled steps. Models have no clock: a claim expires only once its owner has crashed, so a wait that only a timeout ends counts as a deadlock.

## Transactions over HTTP and ADBC

| Code | Model | Properties | Bounds | Seeded bugs |
|---|---|---|---|---|
| Transaction registry (`pkg/server/transactions.blood`), client and driver (`pkg/client/transaction.blood`) | `transaction_model_tests.blood`: one `INSERT`, then commits and rollbacks. Requests and responses are lost, delayed or arrive after the client gave up; one is refused before the server looks at the transaction (401, 429), and another request occupies the transaction; the engine crashes, the server restarts, idle transactions are evicted, outcomes are forgotten. Every transition calls the production functions, so no separate conformance run is needed | The `INSERT` takes effect at most once; a reported commit contains exactly the statements reported as successful; a reported rollback or failure, also `55006` for a statement that is running, means that nothing was committed; anything else is reported as unknown (`08007`) | 2 calls of commit or rollback with 3 attempts each: 308,179 states. 3 calls, run once: 2,825,303 | `INSERT` resent after a lost response, commit after a lost `INSERT`, rollback of a committed transaction taken for a success, earlier lost commit forgotten, engine crash during a commit taken for a failure, 401 or `55006` after a lost commit taken for a failure |
| ADBC cancellation dispatch (`pkg/adbc/cancel_model_tests.blood`) | `DispatchModel`: two registered statements on one connection with send, stop, and stop-all lease transitions | Every dispatched statement receives cancellation on stop/stop-all without double-leasing or losing a remote cancel | 2 statements on 1 connection | |
| Queue of waiting queries (`pkg/server/line.blood`) | `line_tests.blood`: every order in which queries arrive, wait, are called, are cancelled, leave and end, on the code's own `Line` | Every turn is free, given or running; none is free while a query waits; turns go to the first in the queue | 4 queries, 1 and 2 turns, at most 2 waiting | None |
| Engines of the server (`pkg/server/fleet.blood`, `registry.blood`) | `fleet_model_tests.blood`: queries and a transaction wait for a permit, take an engine, run and send their rows; clients cancel or leave, engines crash or don't start. Calls the code's functions for each critical section | An engine runs one query or transaction at a time, a permit always finds an engine, engines with unread results are taken last, permits and engines are given back, an error says cancelled only after a cancel and crashed only after a crash, deadlock freedom | 2 queries, 1 transaction, 1 crash, 1 permit with 2 cancels or 2 permits with none (up to 167,621 states) | Engine not pinned, crashed engine keeps its number, results overlooked, crash reported as a cancel, permit kept |

Commits of autocommit statements are covered by the models above: the client resends only statements that read, and `tests/adbc/check_lost_responses.py` counts the requests that a server receives.
