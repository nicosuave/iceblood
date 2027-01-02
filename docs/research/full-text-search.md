# Full-text search on Iceberg: research and design

As of 23 December 2026. What is built is tracked in [research.md](../research.md#full-text-search), not here.

**In short.** Build an optional inverted index in Puffin files that the table's `statistics` list names, laid out much like Apache Doris's S3 index and ClickHouse's text index. A missing, stale or damaged index may only cost speed: the files it would cover are scanned with the same tokenizer and the same scoring.

Every speed and size below is its authors' own. We reproduced none of them.

- [Techniques, ranked](#techniques-ranked)
- [Where the index lives](#where-the-index-lives)
- [Layout](#layout)
- [Safeguards](#safeguards)
- [Engines and papers, one by one](#engines-and-papers-one-by-one)
- [Build order](#build-order)
- [What was not checked](#what-was-not-checked)
- [Sources](#sources)

## Techniques, ranked

On object storage the number of reads that wait for one another decides latency, so reads come before compression.

| Rank | Technique | From | Why |
|---:|---|---|---|
| 1 | A small term index in memory, then all dictionary blocks of a query in one round, then all postings in one round | Doris SNII, Quickwit's warmup | Doris claims about 10 times faster cold searches on S3 than with its previous index |
| 2 | Sorted, front-coded dictionary blocks, not an FST | ClickHouse, Doris | Walking an FST is many small random reads. ClickHouse had one and dropped it |
| 3 | A rare term's postings inside its dictionary entry | ClickHouse, Doris, Lucene | 90 to 94% of ClickHouse's terms have at most 6 rows, so most lookups end at the dictionary |
| 4 | The index answers the filter, and the text column isn't read | ClickHouse's direct read | The text column is usually the largest |
| 5 | The same answers without an index, by scanning | Pinot on Iceberg, Rottnest, Lance | New files can be searched at once |
| 6 | BM25 statistics of the whole table, gathered before anything is scored | Pinot on Iceberg | nDCG@10 of .312 against .271 with each segment's own |
| 7 | Bit-packed blocks of 128 or 256 rows, and a directory with each block's last row and place | Lucene, Tantivy, turbopuffer | Blocks can be skipped. turbopuffer reports indexes up to 10 times smaller |
| 8 | Positions in a stream of their own, read for candidate blocks only | ClickHouse, Doris | Searches for words never pay for phrases |
| 9 | A document's exact length beside each posting | ParadeDB's arrays of lengths per term | 1,513 page reads became about 30, for about 9% more space |
| 10 | Block-max MAXSCORE over windows of rows, a term at a time | turbopuffer, Lucene | Beats WAND on long queries and suits SIMD |
| 11 | Bitmaps for dense blocks or terms | Lucene, Quickwit (open pull request), ParadeDB | Faster intersections; 7.5% smaller postings in Quickwit; half the p99 of counts in ParadeDB |
| 12 | Merging postings by renumbering rows, without reading text again | ClickHouse, Doris | Cheap upkeep |
| 13 | `LIKE '%word%'` through a scan of the dictionary | ClickHouse | Only where it should leave under 20% of the rows, for patterns of 4 characters or more, and at most 50 large posting lists |
| 14 | A filter for absent terms, read in 32-byte blocks | Doris | Saves the dictionary read for words that aren't there. ClickHouse removed its Bloom filter, so this waits for a measurement |

Left out on purpose:

- **Not scoring very common terms**, as PlanetScale's TIN does. ParadeDB found a wrong entry in the top 10 of 47.8% of queries.
- **Hashed postings** (Airphant). One round trip, but false positives that take a read of the text to weed out.
- **Hierarchical BM25** (arXiv 2608.00229). It gives up exact ranking.

## Where the index lives

| Place | Safe from orphan cleanup | Any catalog | Problem |
|---|---|---|---|
| **Puffin, in the `statistics` list** (chosen) | Yes | Yes | One file per snapshot; expiry drops old entries |
| Puffin, named in a table property | No | Yes | Iceberg's `ReachableFileUtil` doesn't know it, so orphan cleanup deletes it |
| In the data files, after the Parquet footer (arXiv 2608.05441, for vectors) | Yes | Yes | Data files must be rewritten to add or change an index |
| Iceberg's proposed index metadata (PR 16961) | Undecided | Needs new REST routes (PR 16963) | A draft; only a `scalar` type; an index must hold exactly one snapshot's live rows, so any compaction outdates it |
| A store beside the lake (StarTree, Pinot) | n/a | Yes | A second service, and an index that no other engine can use |
| Search files with a log of their own (IndexTables' companion mode) | n/a | Yes | Two tables to keep in step |

What the specification and Iceberg's Java library do, and what follows from it:

- Unknown blob types are allowed in Puffin, and statistics are only informational, so other engines skip ours.
- `TableMetadata.Builder.setStatistics` keeps **one statistics file per snapshot, and the last writer replaces it**. Spark's `ComputeTableStats` writes its own blobs only. So whoever adds an index to a snapshot that has statistics carries the blobs that are there over into its file, NDV sketches included. Where they are too large to copy, an empty `replace` snapshot gives a free slot. If another engine's `ANALYZE` replaces ours, searches scan until the index is refreshed.
- Expiring a snapshot removes its entry, and its file if nothing else names it. Refreshing registers older parts again on the current snapshot.
- `metadata.json` repeats each blob's type, fields and properties but not its place in the file. We put `offset` and `length` in the properties, which saves the read of the Puffin footer. Blobs are few, because each one's metadata is copied into every `metadata.json`.
- Index data has to be encrypted where the table is. We don't write any for such a table.

**Coverage.** A reader takes all index blobs of all statistics entries, whatever snapshot they hang on. Each says which data files it covers, by path. Data files never change, so that stays true. Files that no blob lists are scanned, and files that left the table are ignored. An append outdates nothing, which is the main difference from Iceberg's proposal.

## Layout

One index of one column over a list of data files is a few Puffin blobs, uncompressed so that ranges inside them can be read:

1. **Directory**, read first and kept: format version and required features, tokenizer and its version, covered files with their rows and total length in words, the first term of each dictionary block with the block's place, length and checksum.
2. **Dictionary blocks** of about 64 KB, front-coded with restart points. An entry has the term, how many rows have it, and either the postings themselves or their place *and length*.
3. **Postings**: blocks of row numbers packed as differences, with a block directory of last row, place, and what ranking needs for a bound (highest count, shortest document). Counts and document lengths are streams of their own that only ranking reads.
4. **Positions**, optional, by posting block.

A search for words takes two rounds once the directory is cached: dictionary blocks, then postings. A phrase takes a third, for the positions of rows that have all its words. A word that no covered file has can end the search after the first round.

Rows are addressed as a file's number in the list and the row's position in that file. Deletes don't touch the index: deleted rows are masked when it is read, as for any other filter.

Two deliberate differences from the sources:

- Exact document lengths, stored with the postings (built so at first, then moved to one array for each part: beside the postings they were 27% of an index). Lucene, ClickHouse and Doris keep one rounded byte per document in an array of its own, which costs another read and makes many scores equal.
- One index may cover many data files. ClickHouse, Doris and Pinot have one per part, segment or file, which multiplies requests on a lake of small files.

## Safeguards

Most of these are bugs that shipped and were fixed in the past months.

| # | Trap | Seen in | Guard |
|---|---|---|---|
| F1 | A block's score bound is slightly too low, so the best row is skipped. In 32-bit floats `(k1 + 1) * tf / (tf + norm)` isn't monotone near saturation | Lance 13122, 13146 | Lucene's form, `weight - weight / (1 + tf / norm)`, which stays monotone under rounding. Sums of bounds are widened, as in Lucene's `MathUtil.sumUpperBound`. A scorer that skips nothing is kept as the reference |
| F2 | A bound worked out with one segment's average length and used with the table's | Tantivy, by its own comment | Store the highest count and shortest length, and work the bound out at query time |
| F3 | Rounded lengths lower a bound | Doris uses the saturation limit instead | Lengths are exact |
| F4 | Old postings match after a file is replaced | Lance 12600 | Coverage is by data file path, and only files of the snapshot count |
| F5 | Rows with equal scores come in a different order each time, so pages of results repeat or miss rows | Lance 11995 | Ties go by file, then row |
| F6 | "This word isn't indexed" taken for "no row has it" | Doris, guarded in its source | Two different answers from the reader. The first means scan |
| F7 | A damaged index returns fewer rows and no error | Doris 71701, ClickHouse 138969 | Checksums; first terms and row numbers must ascend; sizes are checked before use |
| F8 | A posting list's length isn't stored, so a remote read runs to the end of the file | ClickHouse 141461 | Every place has a length |
| F9 | `NOT` over an index gives rows whose text is null, or loses them | Doris keeps a null bitmap; ClickHouse doesn't use the index for negation | `NOT` is left to the scan |
| F10 | Index and scan split text differently | Anything with two code paths | One tokenizer for both. Its name and version are in the directory, and a mismatch means scan |
| F11 | A count from the dictionary includes deleted rows | Doris, guarded in its source | Only for files without deletes, and with no other filter |
| F12 | An older version misreads a newer format | Doris, on rollback | A list of required features that an old reader refuses |
| F13 | A search stops early since one segment lacks a word | Quickwit, sound only for one split | Decided for each covered file |
| F14 | Statistics drift between the request that gathers them and the one that scores | Pinot on Iceberg | One snapshot for both |

## Engines and papers, one by one

### Apache Doris SNII

Merged in July 2026 (PR 66052), read at 29c5aab. The closest to what we need: an inverted index made for S3.

- One container per segment. A fixed-size tail is read in one request and points to a metadata directory, each with a checksum.
- The first term of each dictionary block stays in memory, zstd-compressed from 4 KB on. Dictionary blocks aim at 64 KB and are front-coded with restart anchors and a CRC32C.
- An entry holds the postings themselves when they take at most 256 bytes. Below 512 rows a term has one window. From there on windows of 256 rows, or 1,024 from 8,192 rows on, with a two-level directory.
- Row numbers are PFOR-packed differences. Positions are apart, as PFOR, zstd or raw, zstd only when it saves enough.
- Terms that are absent are caught by a blocked Bloom filter, whole in memory up to 256 KiB. A digest of the up to 4,096 most frequent terms lets the planner judge a search without a read. A summary of 3-byte grams per dictionary block serves wildcards.
- Lengths take a byte per document. A null bitmap serves three-valued logic.
- Readers register the ranges they need and fetch them as one round. Neighbouring windows of one term are read together.

### ClickHouse text index

Generally available since 26.2, read at 278376f.

- Files for the sparse index, dictionary, postings, positions and document lengths. A dictionary block has 512 terms, front-coded, and the sparse index stays in memory.
- Up to 6 rows are embedded in the dictionary, up to 12 are varints. The rest was Roaring and is PFor blocks of 128 since 26.10 (PR 127489), in segments of up to 1,048,576 rows with a block index.
- Direct read puts a virtual boolean column in the place of the text column. For `LIKE` and the like the index is only a hint, used when it should leave under 20% of the rows.
- Counts come from the index since 26.8. Intersection picks between leapfrogging and brute force. Headers, terms, absent terms and postings are cached.
- Positions (PR 125630) come in blocks of 128 postings; those of rare terms are embedded. A phrase reads only the blocks that cover candidates.
- BM25: counts and one-byte lengths are stored from 27.1 on (PR 125775, merged on 17 December 2026 after 26.12 had branched). The query side (PR 117519) is open, without pruning and with statistics per shard.
- Merges renumber rows. Functions: `hasToken`, `hasAnyTokens`, `hasAllTokens`, `hasPhrase`, `bm25`.

### turbopuffer

- One key-value entry per block, aiming at 256 postings and never outside 128 to 512, packed with BP128.
- The second version of its index is said to be up to 10 times smaller and up to 20 times faster.
- Block-max MAXSCORE in batches: one term's iterator runs over a window of documents before the next one does. It beats WAND on long queries.

### Lucene 10.4

Read at 022ac71.

- Blocks of 256 with skip data for each block and for every 32. Each keeps all pairs of count and length that could give the best score.
- Dense blocks are bitsets. A term of one document has it in the dictionary.
- `MaxScoreBulkScorer` splits terms into essential and others for each outer window, and scores inner windows into an array. Its BM25 formula is rearranged so that rounding can't break monotonicity.

### Tantivy and Quickwit

Read at 472077a and 8c757b6.

- Blocks of 128. A block's bound is one pair of length and count, picked with the segment's own statistics, which its source says can be too low with other statistics (F2).
- Quickwit keeps a summary of under 0.1% of the split in memory. A warmup then fetches all postings and positions at once, and the search itself does no I/O.
- An open pull request (3119) stores a block as a bitset where that is smaller.

### ParadeDB

From its posts and pull request 295 to its Tantivy fork.

- Bitmaps beside the postings for terms in more than 10% of the documents, which halved the p99 of counts.
- MAXSCORE for three or more dense terms, else WAND.
- An array of lengths per term, in posting order (rank 9).

### Lance

Read at 7d10b0b.

- Partitions with files for terms, documents and postings. Blocks of 128 or 256, bounds for each and for every 32.
- The number of words is stored, so statistics of the whole dataset are exact. Fragments without an index are scanned.
- A brute-force scorer in its tests, which we copy as a method.

### Pinot on Iceberg

arXiv 2611.11031.

- One Lucene index per Iceberg data file, on the servers' disks. Nothing is written to the lake.
- Statistics are gathered over all files before scoring, with k1 = 1.2 and b = 0.75. They ignore filters. Deletion vectors apply at query time.

### Rottnest, LogCloud and Airphant

- **Rottnest** (ICDE 2025): postings point to Parquet pages. It indexes, compacts and vacuums under two rules: an index file that is listed exists, and it agrees with the data it covers. Files without an index are scanned. Seconds of latency, and S3's 5,500 GETs a second per prefix cap it at 10 to 100 queries a second.
- **LogCloud** (VLDB 2025): an FM-index over compressed logs, for any substring.
- **Airphant**: hashed postings, one round trip, false positives to be checked.

### StarTree, IndexTables and OpenSearch

- **StarTree**: a Lucene index per data file in a store of its own; the bucket is only read.
- **IndexTables**: Tantivy splits that record which Parquet files they cover, kept up by comparing lists of files. 45 to 70% smaller than with the data in them.
- **OpenSearch's optimized engine**: Parquet and a Lucene index with the same row order.

### DuckDB FTS

Read at 4cdf0da. Ordinary tables and SQL.

- Words are what is left after a regular expression drops digits and punctuation, then stemmed (Porter), without 571 stop words, which leave gaps in positions.
- `match_bm25(id, 'query')`, k = 1.2, b = 0.75, without pruning. Useful to compare answers with, once its settings match ours.

## Measured beside other engines

`tests/fts/engines.py` over 4 million Hacker News comments (241 million words, 586 MB of Parquet) on a local disk, 4 cores, page cache warm. Each time is the best of five runs after a first one in the same process, in milliseconds. ClickHouse 26.12.1 (from the `chdb` package) and DuckDB 2.0.0 have the texts in tables of their own, iceblood reads the Iceberg table, and Tantivy 0.27 has only the index and the ids.

| Search | iceblood | ClickHouse | DuckDB | Tantivy |
|---|---|---|---|---|
| `clickhouse`, 193 rows | 7.0 | 6.5 | 620 | under 0.1 |
| `postgres` and `vacuum`, 17 rows | 3.3 | 5.4 | 722 | under 0.1 |
| phrase `garbage collector`, 689 rows | 7.2 | 134 | none | 0.1 |
| `python`, 34,744 rows | 8.0 | 9.6 | 598 | 0.4 |
| `the`, 2.4 million rows | 31.0 | 11.0 | 1813 | 17.2 |
| a word that isn't there | 1.0 | 3.9 | 447 | under 0.1 |
| top 10 for `garbage collector` | 7.1 | none | 804 | 0.3 |
| top 10 for `the best database` | 11.8 | none | 2256 | 20.6 |
| top 10 for `the` | 8.9 | none | 1911 | 12.5 |
| Size of the index, MB | 493 | 182 | 151 | 589 |
| Time to make it, seconds | 10 | 20 | 45 | 30 |

- Tantivy's searches count rows, the others also look up the largest id. Tantivy is a library called in a process with the index open, the others plan SQL each time. It was filled through Python, which takes part of its 30 seconds.
- ClickHouse's index and DuckDB's have no positions. ClickHouse reads the text to check a phrase, and DuckDB can't search for one. Of ours 241 MB are positions. They were 280 MB while each block of them had its rows' counts too, which the list has already; a phrase search now reads those from there, which takes as many bytes and no longer. Little more can be won: the fewest bytes that could say where the words are, given each text's length and the counts, are 76% of what is left, and only with arithmetic coding. The rest is 155 MB of rows (137 is the least for rows in random order), 39 of counts, 24 of directories (12 of them the competitive pairs of each block, below), 30 of dictionary and 4 of the texts' lengths.
- The best row is the same everywhere, and Tantivy's scores are ours times 2.2, the factor `k1 + 1` that Lucene left out. DuckDB's have that factor too and take the logarithm to base 10: turned into ours, they agree to within 0.01%. The counts of `the` differ by up to 0.02%, since words are split by ASCII there and by Unicode here.
- Our numbers are of a later build than the others'. The rankings took 126, 519 and 340 ms before the index chose the best rows by itself (T9), and 19, 26 and 34 ms before it unpacked only the texts' lengths it needs, a block of 128 at a time, looked only at rows that got a score, unpacked eight numbers at once, and copied what it read with `memcpy`. The ranking for `the` took 16.7 ms until each block had its competitive pairs of count and length (SV5): of its blocks 3% are unpacked now, all were before. The other rankings didn't change, on simulated S3 (20 ms a request) either, where 170 ms are nearly all waiting.
- With every 50th row deleted the rankings take 36, 65 and 72 ms: the deleted rows are looked up in the index too, to take them off the statistics.
- Of the rankings `the best database` is faster than in Tantivy, on 4 cores against its one. We are still behind for rare words: of the 7 ms about a third goes to reading the ten rows from the table, and one or two to opening the table and planning the query each time. We are also behind ClickHouse in handing over long lists of rows.

### Rankings beside Lucene

`tests/fts/lucene.py`, 1 January 2027, at #2199: the same 4 million comments, now in Lucene 10.6.1 on Java 25 (128-bit vectors), in a Linux container with 8 CPUs on an Apple M5 Max. Lucene splits texts by a copy of our word rule and has the same k1 and b, counts no hits, and reads the ids of the best rows from doc values. Medians of 90 warm runs in ms, 3 rounds in turns, one query at a time. "4 threads" is Lucene's better way to use them, one segment cut in four.

| Query | Top | Lucene, 1 thread | 4 threads | iceblood, 1 worker | 4 workers |
|---|---:|---:|---:|---:|---:|
| `the` | 10 | 0.14 | 0.15 | 0.78 | 0.86 |
| `python` | 10 | 0.03 | 0.05 | 0.66 | 0.78 |
| `garbage collector` | 10 | 0.04 | 0.05 | 0.99 | 1.03 |
| `the best database` | 10 | 0.22 | 0.19 | 1.96 | 1.41 |
| `what is the best way to store time series data` | 10 | 4.20 | 1.61 | 6.09 | 3.47 |
| 23 words | 10 | 10.45 | 4.12 | 16.58 | 8.85 |
| geometric mean of 9 queries | 10 | 0.34 | 0.27 | 2.20 | 1.77 |
| geometric mean of 9 queries | 100 | 0.69 | 0.48 | 3.20 | 2.36 |

- **Lucene is faster on a warm index:** 6.5 times for the top 10, with one thread and with four, and 4.6 and 4.9 times for the top 100. For one rare word it is over 20 times, for the longest query 1.6 times. Ours includes the whole statement with parsing, planning and reading the rows from the table, of which Lucene's has only the ids. Before #2196 to #2199 iceblood took 8.9 ms with one worker and 4.2 with four for the top 10.
- **Segments:** Lucene's default merging left 4 segments, 0.43 ms on one thread for the top 10 against 0.34 with one segment. Its own threads work on whole segments, so they don't help with one segment (0.34 ms). Our index had 4 parts.
- **The best rows differ, and why is known.** Of the top 100, 83 to 99 are in both, of the top 10 at least 8. Lucene stores a text's length in one byte, so lengths from 41 words on are rounded down, to within an eighth; ours are exact. The formula computed again in Python gives our scores to 1e-9 with exact lengths and Lucene's to 1e-5 with rounded ones, and each system's rows are the best by its own. Lucene also leaves the 625,136 texts without a word out of its average length and number of texts, which we count.
- **Index:** 520 MB in one segment against 493 MB, both with positions. Ours took 2.9 s to build. Lucene's 14.4 s, and 5.4 s more for one segment, include sending it the texts through Python.

## Build order

1. Word and phrase filters in SQL that scan.
2. Puffin reader and writer and the list of covered files, shared with vector search.
3. The index: build it, look words up, hand the rows to the Parquet scan.
4. BM25 by brute force with statistics of the whole table. It stays as the reference.
5. BM25 from the index, then with block bounds.
6. Upkeep: index only new files, merge small parts, renumber after compaction.

## What was not checked

- Other engines over object storage. Their speed was measured only on a local disk (above).
- StarRocks has an inverted index too; neither it nor ParadeDB's own source was read. Papers on superblock pruning were found and not read.
- ClickHouse's design discussion on phrases (issue 101473) couldn't be opened. Its merged code was read.
- What Trino does with statistics files it didn't write.
- Whether AWS Glue, S3 Tables and R2 keep statistics entries they don't know.

## Sources

**Iceberg**: [Puffin specification](https://iceberg.apache.org/puffin-spec/), [table specification](https://iceberg.apache.org/spec/), pull requests [16961](https://github.com/apache/iceberg/pull/16961), [16963](https://github.com/apache/iceberg/pull/16963), [18187](https://github.com/apache/iceberg/pull/18187) and [15311](https://github.com/apache/iceberg/pull/15311), and posts on [secondary indexes](https://iceberglakehouse.com/posts/iceberg-secondary-indexes-rest-puffin-lifecycle/) and [REST routes for them](https://datalakehousehub.com/blog/iceberg-rest-catalog-indexes-puffin-blobs/).

**Engines**: Doris [66052](https://github.com/apache/doris/pull/66052), [71701](https://github.com/apache/doris/pull/71701). ClickHouse [on object storage](https://clickhouse.com/blog/clickhouse-full-text-search-object-storage), [117519](https://github.com/ClickHouse/ClickHouse/pull/117519), [125630](https://github.com/ClickHouse/ClickHouse/pull/125630), [125775](https://github.com/ClickHouse/ClickHouse/pull/125775), [127489](https://github.com/ClickHouse/ClickHouse/pull/127489), [138969](https://github.com/ClickHouse/ClickHouse/pull/138969), [141461](https://github.com/ClickHouse/ClickHouse/pull/141461). turbopuffer on [postings](https://turbopuffer.com/blog/fts-v2-postings) and [MAXSCORE](https://turbopuffer.com/blog/fts-v2-maxscore). ParadeDB, [part 1](https://paradedb.com/blog/opening-a-closed-tin) and [part 2](https://paradedb.com/blog/opening-a-closed-tin-part-2). [Quickwit 101](https://quickwit.io/blog/quickwit-101). Lance [11995](https://github.com/lance-format/lance/pull/11995), [12600](https://github.com/lance-format/lance/pull/12600), [13122](https://github.com/lance-format/lance/pull/13122), [13146](https://github.com/lance-format/lance/pull/13146). [StarTree](https://startree.ai/resources/full-text-search-on-iceberg/). [IndexTables](https://indextables.io/blog/companion-mode-0.5.0). [OpenSearch](https://aws.amazon.com/blogs/big-data/inside-the-amazon-opensearch-service-optimized-engine/).

**Papers**: [Pinot on Iceberg](https://arxiv.org/html/2611.11031v1), [Rottnest](https://theory.stanford.edu/~aiken/publications/papers/icde25.pdf), [LogCloud](https://theory.stanford.edu/~aiken/publications/papers/vldb25.pdf), [Airphant](https://arxiv.org/pdf/2112.13323), [Hierarchical BM25](https://arxiv.org/html/2608.00229v1), [vector indexes inside Parquet](https://arxiv.org/html/2608.05441v1), [vector indexes in Puffin](https://arxiv.org/html/2606.04196v1).
