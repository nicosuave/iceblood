# Parquet decoding, encodings and file layout

*Written on 24 December 2026. Timings marked "measured" come from [tests/parquet-decoding](../../tests/parquet-decoding/README.md): iceblood at 9c26148 against DuckDB 2.0.1 on a 4-core x86-64 container. All other numbers are the authors' own. The status of each technique is in [the list](../research.md#parquet-decoding-and-layout).*

In full scans, iceblood decodes plain, dictionary and Zstandard columns at or above DuckDB's speed. It is 1.3 to 2.0 times slower on `BYTE_STREAM_SPLIT`, `DELTA_LENGTH_BYTE_ARRAY`, `DELTA_BINARY_PACKED`, LZ4 and lists. Our own writer picks `DELTA_LENGTH_BYTE_ARRAY` for text without a dictionary. A trial patch, since merged, puts it and `BYTE_STREAM_SPLIT` ahead of DuckDB.

Row group size turned out to matter less than expected: between 262,144 and 4,194,304 rows, remote scans take the same time within about 10%.

## Ranking

Ordered by expected gain on remote Iceberg tables: how common the data is, times what was measured.

| # | Change | Evidence | Applies to |
|---|---|---|---|
| 1 | Read `DELTA_LENGTH_BYTE_ARRAY` without rewriting it as plain values | Measured, trial: 32.2 to 17.3 ns a row, 23.2 to 8.5 with 1% selected | Text without a dictionary in every table iceblood writes |
| 2 | Decode repetition and definition levels into offsets directly | Measured: lists 1.3 to 2.0 times slower than DuckDB; cause read from the code, not profiled | Tables with lists and maps |
| 3 | Stop decompressing and decoding after the last selected row of a page | Measured: a 1% filter saves almost nothing on compressed or delta pages | Selective scans without a clustered filter column |
| 4 | Accept footers that name unknown encodings; fail only when such a chunk is read | Measured: `count(*)` fails on a file with one ALP column | Files from newer writers |
| 5 | Transpose `BYTE_STREAM_SPLIT` in blocks | Measured, trial: 7.8 to 3.2 ns a row | Floating-point columns from writers that opt in |
| 6 | Read ALP (encoding 10) | Format 2.14.0; measured size 3.03 bytes for prices with two decimals | Floating-point columns, as writers adopt it |
| 7 | `COPY`: 262,144 rows a row group on object storage, not 122,880 | Measured: 10 to 25% less time | Files written by `COPY` |
| 8 | Answer `length(s)`, `s = ''` and `s <> ''` from lengths alone | DuckDB 2.0.1 has it; not timed | Filters and aggregates on text |
| 9 | Honour `write.parquet.row-group-size-bytes`, `page-size-bytes`, `page-row-limit` and `dict-size-bytes` | None of them is read by our writer | Tables shared with Spark |
| 10 | Parse only the projected columns of a footer | arrow-rs: 3 to 9 times faster footers with a hand-written parser, before skipping columns | Wide tables with many files |
| 11 | Fuse unpacking and prefix sum for `DELTA_BINARY_PACKED`, and skip in miniblocks | Velox: scan CPU of Q12 5.04 to 1.11 s. Measured: ours is 1.2 to 1.4 times slower than DuckDB; one attempt of ours gained nothing | Keys and dates |
| 12 | Write `SizeStatistics` and `nan_count` | Format 2.10 and 2.13 | Memory estimates for text and lists; pruning on doubles in other engines |

## Decode speed today

### Flat columns

One worker, 8 M rows, nanoseconds per row, best of 4. The filter is on a second, scattered plain column, whose cost is included. "Trial" is the patch that was merged later.

| Encoding, codec | Rows selected | iceblood | Trial | DuckDB |
|---|---|---:|---:|---:|
| `BYTE_STREAM_SPLIT` double | all | 7.8 | 3.2 | 3.8 |
| | 1% | 8.4 | 3.1 | 5.5 |
| `BYTE_STREAM_SPLIT` double, zstd | all | 12.7 | 8.5 | 12.5 |
| | 1% | 22.2 | 16.9 | 23.1 |
| `DELTA_LENGTH_BYTE_ARRAY` text | all | 32.2 | 17.3 | 19.7 |
| | 1% | 23.2 | 8.5 | 13.6 |
| `DELTA_BYTE_ARRAY` text | all | 33.1 | | 47.1 |
| Plain text | all | 24.5 | | 35.7 |
| | 1% | 17.5 | | 15.6 |
| Plain text, zstd | all | 34.1 | | 49.0 |
| Dictionary text | all | 2.2 | | 2.9 |
| `DELTA_BINARY_PACKED` INT32 key | all | 4.7 | | 3.4 |
| `DELTA_BINARY_PACKED` INT64 key | all | 4.3 | | 3.2 |
| Plain INT64 | all | 2.5 | | 2.8 |
| Dictionary INT64 | all | 2.2 | | 2.6 |
| Dictionary INT64, 10% nulls | all | 4.4 | | 6.2 |
| Plain INT64, zstd | all | 12.2 | | 14.8 |
| Plain INT64, LZ4 | all | 6.9 | | 4.7 |
| | 10% | 12.4 | | 8.3 |
| Plain INT64, Snappy | all | 7.5 | | 7.8 |
| | 50% | 14.7 | | 11.5 |

- **Causes.** `plain_from_split` in `encoding/rewrite.blood` pushes one byte at a time. `plain_from_delta_lengths` copies a page into plain layout, and the strings are then copied once more into `StrTable`.
- **Trial patch.** Doubles are transposed as 8x8 byte blocks in 64-bit registers, so it needs no wider vector lanes. Lengths are decoded once and checked against the page: none negative, none from 2^31 on, and their sum within the page. The string bytes are then appended with one copy. The package's 111 tests pass. Other widths than 8 use a plain loop per stream.
- **Zstandard isn't the gap.** Blood's own decoder keeps up with the C library inside DuckDB. LZ4 doesn't.
- **Selectivity barely helps.** A page is decompressed and, for delta encodings, decoded whole, whatever the filter left.

### Lists and structs

4 M rows with lists of three integers or two strings, uncompressed, one worker, nanoseconds per row.

| Query | iceblood | DuckDB |
|---|---:|---:|
| `sum(len(l))` | 24.2 | 16.0 |
| `sum(l[1])` | 33.3 | 17.4 |
| `sum(l[1])`, 1% of rows | 36.4 | 21.1 |
| `sum(x)` over `unnest(l)` | 42.8 | 32.3 |
| `max(t[1])`, strings | 36.1 | 17.9 |
| `sum(s.a)` | 1.8 | 3.2 |

Both kinds of levels are decoded into 32-bit arrays by `read_levels`, checked in a second pass, copied by a loop of pushes into `RowCursor`, and scanned again to find where rows start. `sum(len(l))` needs only the levels and still takes 24 ns, so levels are most of the cost. Velox extracts them from packed bits with PEXT ([issue 17994](https://github.com/facebookincubator/velox/issues/17994)). Blood has no PEXT, but levels of width 1 and 2 can be handled as bit masks: row starts are the entries whose repetition level is 0, and offsets follow from the positions of those bits.

## Selective decoding

| Source | Technique | Safeguard or limit |
|---|---|---|
| [ClickHouse 123618](https://github.com/ClickHouse/ClickHouse/pull/123618) | Evaluates the filter inside the RLE and dictionary decoder: ClickBench Q31 takes 0.64 of the time, Q32 0.73 | No gain when very few rows pass |
| [ClickHouse 124186](https://github.com/ClickHouse/ClickHouse/pull/124186) | Gathers plain values by 64-row mask blocks: 0.69 to 0.76 | Returns early when every row passes |
| [arrow-rs 8733](https://github.com/apache/arrow-rs/pull/8733) | Chooses between a bitmap and runs for the selection | Bitmap when runs average under 32 rows |
| [DataFusion 23420](https://github.com/apache/datafusion/pull/23420) | Filter pushdown on by default, still a draft | Loses on TPC-H, and by 1.85 to 2 times with network latency. The gate needs at least 3 columns that aren't filtered |
| Selection pushdown (SIGMOD 2023) | Selects on packed values with BMI: scans 2.2 to 4.6 times faster | Needs PEXT; compression takes most of the gain away |
| LiquidCache (PVLDB 18) | Filters on encoded data in a cache | Decoding was over 90% of CPU for pushdown |

DataFusion's result supports how iceblood fetches: what to request and what to decode are separate decisions. A filter may save decoding without delaying the request for the other columns.

For ranking item 3, a Zstandard frame consists of blocks of at most 128 KB. A 1 MB page can stop at the block with the last selected row, and `DELTA_BINARY_PACKED` can stop at that row's miniblock. The front of the page can't be skipped, as later blocks refer to it. With *k* rows picked at random from a page, the last lies at *k* / (*k* + 1) of it, so the saving is large only for one or two rows a page. Smaller pages help more (see below).

[Velox 17994](https://github.com/facebookincubator/velox/issues/17994) lists the same work for its own reader: per-page overhead (100 ns less), delta skips (over 100 times faster), and bulk `BYTE_STREAM_SPLIT`. Its [delta decoder](https://velox-lib.io/blog/parquet-delta-decoding) unpacks four values from a 64-bit load for widths up to 16 and sums them in the same step. Ours unpacks 8 values with shuffles and then sums one at a time. A trial that joined both loops stayed within noise (between 8% faster and 30% slower) and was dropped.

## New encodings

| Encoding | State | Readers | For iceblood |
|---|---|---|---|
| ALP | In format 2.14.0 (11 September 2026), id 10. Vectors of 1,024 values by default, each with exponent, factor, frame of reference, packed bits and exceptions | parquet-rs 60. Not pyarrow 27.0.0 (writing) or DuckDB 2.0.1 (checked); parquet-java and Go in progress | Read it now, write it only on request until Spark and Trino can read it |
| FSST and OnPair | Draft: codes of 8, 12 or 16 bits. OnPair on 13 text columns: ratio 3.57 against 2.75 for plain with zstd, decoding 4,493 against 895 MB/s. Web logs still favour zstd | None | Wait for an id |
| PFOR, with a delta mode | Prototype | None | Wait |
| `FINITE_VECTOR`, pages that aren't contiguous | Discussed | None | Relevant to vector search |

**ALP file, measured.** `tests/parquet-decoding/alp.parquet` has a plain column, an ALP column and another plain one. iceblood fails with `UnsupportedEncoding { code: 10 }` on all of them and on `count(*)`, since `decode_column_metadata` converts every chunk's `encodings` list and stops at an unknown value. An unknown codec does the same. DuckDB 2.0.1 rejects the file as well. A reader needs only the encoding in each page's header; the list is informative.

**`BYTE_STREAM_SPLIT` isn't a good default for writing.** On doubles with two decimals and zstd, the whole test file has 7.6 bytes a row, against 6.1 for plain with zstd. ALP needs 3.03 bytes a value there without any codec. For columns of money stored as doubles, ALP is the encoding to wait for.

**ALP's frame of reference as a zone map.** A vector's reference and bit width bound its integers, so vectors without a match can be skipped before unpacking. FastLanes describes it for its format. Exceptions lie outside these bounds and must be tested on their own.

## Footers

| Proposal or change | What it does | State |
|---|---|---|
| [arrow-rs parser](https://arrow.apache.org/blog/2025/10/23/rust-parquet-metadata/) | Decodes Thrift straight into its final structures: 3 to 9 times faster. Its design allows skipping the statistics of columns that no query needs | Released in 57.0.0 |
| [Modular footer](https://github.com/apache/parquet-format/issues/622) | Schema, placement and statistics as separate modules, stored as Parquet pages. For 105 columns and 7,350 chunks: 4.5 ms with Thrift, 0.03 ms for one column | Not decided |
| Jump table | Offsets into the Thrift footer: 0.03 ms for one column, 0.46 ms for all | An alternative in the same discussion |
| IEEE 754 total order, `nan_count` | Defined bounds with NaN and zeros | Format 2.13.0. We read both, and pruning on numbers doesn't depend on the declared order |

Thrift can't be read at random, but fields can be skipped without building anything. For a table with hundreds of columns, that leaves the statistics of the projected and filtered ones only.

## File layout for remote reads

### Row group size, measured

TPC-H SF4 `lineitem` in one file, ordered by `l_shipdate`, written by `COPY` with Snappy. Three workers, plain HTTP to `s3sim`, 30 to 40 ms to first byte, 90 MB/s a connection, 600 MB/s in all, cold, median of 3. Requests in brackets.

| Query | 122,880 rows | 262,144 | 1,048,576 | 4,194,304 |
|---|---:|---:|---:|---:|
| Q1-like, 7 columns | 0.47 s (198) | 0.41 s (187) | 0.41 s (65) | 0.43 s (124) |
| Q6 | 0.20 s (36) | 0.17 s (23) | 0.17 s (35) | 0.18 s (31) |
| Sum of one column | 0.37 s (199) | 0.33 s (95) | 0.35 s (25) | 0.35 s (36) |
| One day, 3 columns | 0.17 s (9) | 0.13 s (5) | 0.13 s (5) | 0.13 s (8) |
| One order, unsorted column | 0.40 s (202) | 0.35 s (98) | 0.39 s (28) | 0.35 s (44) |

With 100 to 130 ms to first byte, 50 MB/s a connection and 300 MB/s in all, the picture is the same: Q1 1.06, 0.92, 0.93 and 0.97 s; one day 0.51, 0.39, 0.40 and 0.39 s.

- **262,144 rows, the default for Iceberg writes, is fine.** Splitting large row groups across workers and requests and pruning by page make bigger ones neither better nor worse.
- **122,880 rows, `COPY`'s default from DuckDB, costs 10 to 25%.** Q1 reads 8% more bytes, the footer grows from 150 to 315 KB, and requests double for one column.
- **Requests cost money, and connections may be scarce.** The simulator allowed over 180 connections at once. A client that does best with 8 to 32 has to queue 187 requests where 65 would do. This wasn't measured here and is the case for row groups of about 1 M rows.

### What others use

| Writer | Row group | Page |
|---|---|---|
| parquet-java, Iceberg | 128 MB | 1 MB or 20,000 rows; Iceberg's dictionary limit 2 MB |
| parquet-rs, pyarrow | 1,048,576 rows | 1 MB |
| DuckDB | 122,880 rows | |
| iceblood | 262,144 rows (`COPY` 122,880) | 16,384 rows |
| Vortex | Zones of 8,192 rows | Blocks of about 1 MiB, chosen for S3 |
| Lance | | Chunks of 4 to 8 KiB inside 8 MiB pages |

[Opteryx](https://dev.to/opteryxsql/one-number-two-jobs-oh2) splits the two roles of a row group. It writes four groups of 65,536 rows with each column's chunks side by side, so one request brings 262,144 rows of a column while workers and statistics use the small groups. Its row groups alone raised requests 3.6 times; laid out in fours they fell 6% below the old files, with 10% more bytes and footers 3.5 times as large. iceblood gets most of this from page indexes and splitting, so it isn't in the ranking.

## Lessons from newer formats

| Format | Idea | In Parquet, for us |
|---|---|---|
| BtrBlocks ([SIGMOD 2023](https://www.cs.cit.tum.de/fileadmin/w00cfj/dis/papers/btrblocks.pdf)) | Encodings chosen from a sample of 10 runs of 64 values per 64,000, cascaded 3 deep. Scans from S3 cost 1.8 times less than Parquet with zstd, though files are larger (ratio 5.28 against 6.05) | Our writer already weighs size against decode time on samples (W11). Its result says scans on fast links are bound by decoding, not the network |
| FastLanes | Encodings by segments, transposed for any vector width; reports that Parquet with zstd is 2% larger on Public BI and 15% smaller on TPC-H | Decoding, not size, is what new formats gain |
| Vortex 0.99 | No general codec by default, statistics per 8,192 rows at the end of the file, filters on encoded arrays | Our pages of 16,384 rows with exact bounds are close |
| Lance 2.1 ([paper](https://arxiv.org/html/2504.15247)) | Small chunks for random access. A well configured Parquet file reads single rows 60 times faster than with defaults, on NVMe; S3 gains nothing from reads under about 100 KB | Pages under 100 KB don't pay on object storage |
| [Nimble](https://github.com/facebookexternal/nimble) | FlatBuffers metadata for tens of thousands of columns, recursive encodings | Same goal as the modular footer. No stable format yet |
| [Do GPUs Really Need New Tabular File Formats?](https://arxiv.org/html/2602.17335) | Tuned Parquet is enough. Compress a chunk only when that saves over 10% | Our cost model (W11) covers it |

## Not worth building

| Technique | Reason |
|---|---|
| Our own Zstandard decoder | Blood's keeps up with DuckDB's. [zrip](https://docs.rs/crate/zrip/0.3.1), a recent one in Rust, reaches 52 to 78% of the C library on compressible data |
| Selection on packed values with PEXT | Blood 0.0.19 has no such intrinsic, and compressed pages take most of the gain away |
| Row groups under 100,000 rows | Slower here and in Opteryx' remote measurements |
| Writing ALP or FSST by default | Too few readers for shared tables |

## Limits

- Decode timings are of synthetic data in one container and vary by about 10% between runs, more for the fastest cases. The table joins two runs: rows with a trial number come from the second.
- Bytes and requests are exact. Times over `s3sim` share a machine with the engine.
- The cause of slow lists was read from the code, not profiled. ALP decoding speed wasn't measured by us.
- Rows are uncompressed unless a codec is named, which overstates decoding's share for most tables.
- Papers were read through a tool that answers questions about a page. SIGMOD and PVLDB papers named without a link were read as such answers too; read them in full before building.
- **Not read**, as GitHub limited the fetch service: Apache Doris 71907, DuckDB 29268, ClickHouse 128139 and issue 123483, and the Zstandard decoder of db-core. The F3 paper's PDF couldn't be fetched.
- Photon and Snowflake's readers are closed source and aren't covered.
