# Vector search on Iceberg: research and design

As of 23 December 2026. What is built is tracked in [research.md](../research.md#vector-search), not here. The [full-text research](full-text-search.md) shares the sidecar files described here.

**In short.** Build one cluster index (IVF) over many data files, in Puffin files that the table's `statistics` list names. Give each row a second copy placed by SOAR, store 1-bit RaBitQ codes in list order, and keep the raw vectors beside them so that the last step ranks by exact distance. Rows that the index doesn't cover are scanned. The index is used only where the query asks for approximate results, through functions named `approx_*`. The plain distance functions always give the exact answer.

There are two kinds of numbers below. Those under [What we measured](#what-we-measured) are ours. All others are their authors' own, and we reproduced none of them.

- [Techniques, ranked](#techniques-ranked)
- [What we measured](#what-we-measured)
- [Clusters or a graph](#clusters-or-a-graph)
- [Codes and re-ranking](#codes-and-re-ranking)
- [Filters](#filters)
- [Where the index lives](#where-the-index-lives)
- [Layout](#layout)
- [Upkeep: appends, deletes, compaction](#upkeep-appends-deletes-compaction)
- [SQL](#sql)
- [Search by text and vector together](#search-by-text-and-vector-together)
- [Safeguards](#safeguards)
- [Engines and papers, one by one](#engines-and-papers-one-by-one)
- [Build order](#build-order)
- [What was not checked](#what-was-not-checked)
- [Sources](#sources)

## Techniques, ranked

On object storage a search is judged by its recall, the reads that wait for one another, the requests and the bytes. They come in that order here.

| Rank | Technique | From | Why |
|---:|---|---|---|
| 1 | Exact search that is fast: SIMD distances, and a top-k that reads other columns only for the winners | DuckDB, ClickHouse | It answers every query without an index, ranks what an index finds, and covers new files |
| 2 | Clusters rather than a graph | SPANN, turbopuffer, ClickHouse's open pull requests | Lists are read side by side, in 2 rounds. A graph takes 7 to 43 |
| 3 | One index over many files | turbopuffer, ClickHouse 134719 | Ours read 2.4 times fewer rows and 2.5 times fewer lists than 10 indexes at the same recall |
| 4 | 1-bit RaBitQ codes, then exact re-ranking | turbopuffer, Lance, Elasticsearch | 32 times smaller than floats. Ranking the best 50 to 100 again lost almost nothing |
| 5 | Raw vectors in the sidecar, at a fixed stride | Lance, Milvus' refine step | A candidate costs about 3 KB, against a whole Parquet page |
| 6 | A second copy of each row, placed by SOAR | Google's ScaNN, Elasticsearch | Same recall from half the lists, so half the requests, for twice the codes |
| 7 | Uncovered files scanned, and merged with what the index finds | turbopuffer, Lance | An append needs no index work before it can be found |
| 8 | A plan by cost: scan when few rows pass the filter | SIEVE, StarRocks, Lance 12696 | Approximate search is weakest where an exact one is cheapest |
| 9 | Lists skipped when the filter leaves nothing in them | turbopuffer | Saves requests, but needs an index of the filter's column by list |
| 10 | Lists probed until a recall estimate is met | Quake, Lance | Nobody can guess a good number of probes. Later, since it needs calibration |
| 11 | Splitting and merging lists as data changes | SPFresh | Only pays once many appends have piled up. A new small index per append comes first |

Left out on purpose:

- **HNSW and DiskANN.** Each step waits for the one before. See [Clusters or a graph](#clusters-or-a-graph).
- **Product quantization.** It needs a trained codebook and has no usable error estimate. RaBitQ needs neither and is reported as more accurate at the same size, by its own authors.
- **One index per data file or row group.** It is easier to keep up, and the wrong shape for a lake with many files.
- **SPANN's pruning of lists by distance** without bounds. It did worse than a fixed number of lists on our data.
- **4-bit centroids.** They lost 3 to 8 points of recall at the same number of lists. 8 bits lost nothing.

## What we measured

The data is VectorDBBench's Cohere set: 1 million Wikipedia passages, 768 dimensions, cosine distance, its 1,000 queries and its true neighbours. k is 10. The clusters come from k-means on a sample of 131,000 rows. The scripts were Python with FAISS outside this repo, used only to choose the design; they say nothing about iceblood's speed.

"Reached" is the share of the true 10 nearest that lie in the lists probed. It is the best recall possible with those lists.

### Lists probed, and a second copy of each row

2,048 lists over the whole table. They are far from even: 6 rows at the 5th percentile, 427 at the median, 1,227 at the 95th and 2,469 in the largest.

| Lists probed | One copy: reached / rows read | Second-nearest list: reached / rows | SOAR (λ = 1): reached / rows |
|---:|---|---|---|
| 8 | .790 / 6,600 | .875 / 14,000 | .884 / 12,500 |
| 16 | .870 / 13,000 | .931 / 27,700 | .940 / 24,700 |
| 32 | .926 / 25,500 | .964 / 54,300 | .973 / 48,500 |
| 64 | .963 / 50,100 | .985 / 106,600 | .989 / 95,600 |
| 128 | .984 / 98,300 | .995 / 208,000 | .997 / 188,000 |
| 256 | .996 / 192,000 | .999 / 405,000 | .9997 / 369,000 |

For the same rows read, a SOAR copy gives the same recall or slightly more with half the lists. So it saves requests, not bytes. It beats the plain second-nearest list on both counts.

### One index, or one per file

The same rows as 10 files of 100,000, each with 205 lists of its own:

| Lists probed in each file | Reached | Rows read | Lists read in all |
|---:|---:|---:|---:|
| 1 | .516 | 8,000 | 10 |
| 2 | .682 | 15,800 | 20 |
| 4 | .816 | 30,800 | 40 |
| 8 | .906 | 60,200 | 80 |
| 16 | .962 | 117,900 | 160 |
| 32 | .987 | 230,000 | 320 |

For .96, ten indexes read 160 lists and 118,000 rows. One index reads 64 and 50,000. The gap should grow with the number of files.

### Bits per dimension

RaBitQ codes, 200 queries, 64 lists, so that .9635 is the most that can be reached. The best candidates by code are ranked again by exact distance:

| Bits | 10 ranked again | 15 | 20 | 30 | 50 | 100 | 200 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | .794 | .901 | .937 | .957 | .961 | .963 | .9635 |
| 3 | .921 | .962 | .9635 | .9635 | | | |
| 5 | .948 | .9635 | .9635 | | | | |
| 8 | .961 | .9635 | | | | | |

One bit and 50 to 100 candidates lose at most a quarter of a point. Five bits save about 40 reads of 3 KB, and make every code five times larger.

### Centroids

| Centroids kept as | 16 lists | 32 | 64 | 128 |
|---|---:|---:|---:|---:|
| 32-bit floats | .870 | .926 | .963 | .984 |
| 8 bits | .871 | .926 | .963 | .984 |
| 4 bits | .791 | .856 | .910 | .955 |
| Two levels, 8 of 45 roots followed (518 centroids compared) | .857 | .909 | .942 | .957 |
| Two levels, 16 of 45 roots followed (975 compared) | .867 | .923 | .959 | .978 |

A tree over the centroids costs recall. At 8 bits, 2,048 centroids are 1.6 MB, so they are read whole and cached. A tree is needed only when the centroids are too large for that, at some tens of millions of rows.

### Pruning lists by distance

SPANN skips a list whose centroid is farther than (1 + ε) times the nearest. On squared distances:

| Rule | Lists on average | Most | Reached | Worst twentieth of queries, at most |
|---|---:|---:|---:|---:|
| ε = .25 | 29 | 330 | .897 | .60 |
| ε = .30 | 51 | 512 | .938 | .70 |
| ε = .35 | 82 | 512 | .962 | .80 |
| Always 45 | 45 | 45 | .947 | .70 |
| Always 60 | 60 | 60 | .961 | .80 |
| Always 90 | 90 | 90 | .974 | .80 |

A fixed number is better at every cost here. *Built since* with bounds of 24 and 64 lists, which keep easy queries from too few and others from too many: see [the second review](search-second-review.md#search-effort). It isn't a verdict on Quake's method, which estimates recall and wasn't tried.

### What a search should cost

This is arithmetic from the tables, not a measurement. A code of 768 bits is 96 bytes, and about 112 with its factors and row address.

| | Rounds | Requests | Bytes |
|---|---:|---:|---:|
| Directory and centroids, cached afterwards | 1 | 1 or 2 | 1.6 MB |
| 32 lists of codes, with SOAR copies | 1 | 32 at most | 5.4 MB |
| 50 to 100 raw vectors | 1 | up to 100, fewer where they lie close | 0.15 to 0.3 MB |
| The exact scan of the same million rows | | | 3,070 MB before compression |

The index takes 224 MB for codes with two copies and 3,070 MB for raw vectors. That second figure is the honest price of rank 5: the vectors are stored twice, once in Parquet and once here. The raw copy is therefore optional. Without it candidates are ranked from Parquet, where one vector costs its whole page. The index with SOAR and 1-bit codes together was not measured, only each alone.

## Clusters or a graph

A cluster index groups vectors and reads the lists nearest to the query. A graph links each vector to near ones and walks along the links.

| | Clusters (IVF, SPANN) | Graph (HNSW, DiskANN) |
|---|---|---|
| Rounds that wait for each other | 2 or 3 | 7 at .7 recall, 43 at .995 (arXiv 2511.14748) |
| Bytes a query | 9 to 95 times more: 2.5 to 256 MB in the same paper | Fewer |
| Reads | Long and side by side, which object storage likes | Many small ones in a chain |
| Building | k-means on a sample, then one pass | A search for every row inserted |
| Merging | Lists are joined | The graph is mostly rebuilt |
| Filters | Rows in a list are masked | Masked rows break paths |
| Wins | Few searches at once, fewer dimensions, small types | Many searches at once, very high recall |

The paper's result isn't one-sided: with many searches at once, or for very high recall, the graph wins on remote storage too, because clusters use up the bandwidth first. Small codes move that point, since they shrink exactly the bytes that clusters waste. The paper's SPANN stored whole vectors in its lists.

turbopuffer makes the same choice for the same reason, with at most two round trips against a dozen or more. ClickHouse has HNSW today, in memory, and its two open pull requests for larger data are both clusters.

## Codes and re-ranking

**RaBitQ** turns a vector's difference from its centroid by a random rotation, and keeps the sign of each dimension. Three stored factors turn the code's inner product into an estimate of the distance and an error width. Comparing means XOR and popcount, or table lookups with SIMD. More bits per dimension are possible, with the sign bits first, so that a search can start with one bit.

- The rotation can be made of random sign flips and Hadamard transforms, which is fast and needs a few bits per dimension to store. The library pads the dimensions and saves the rotation with the index.
- **The error width is a probability, not a promise.** The library says so. Lance pruned by it, lost true results, saw the top 10 change with k, and took it out (10778, 10779). So codes only choose which candidates are ranked exactly, and their number is fixed.
- Accuracy against other codes is disputed between authors. RaBitQ's say it beats TurboQuant (arXiv 2604.19528). Both use the same storage.

| Code | Bytes at 768 dimensions | Training | Notes |
|---|---:|---|---|
| 32-bit floats | 3,072 | none | Exact |
| Scalar, 8 bits | 768 | Ranges | Milvus uses it to refine |
| RaBitQ, 5 bits | about 480 | none | Lance's default |
| Product, 96 parts | 96 | Codebook | Drifts when the data does |
| RaBitQ, 1 bit | 96 | none | Chosen |

**Re-ranking** reads the original vectors of the best candidates. Milvus reports the difference that it makes on 10 million rows: 1-bit codes alone are fast and inaccurate, and with a refining step reach 94.7% at 864 queries a second, against 95.2% at 236 for uncompressed lists.

From a Parquet file one candidate costs a page. Pages of 1 MB are common, so 100 candidates could be 100 MB. That is why the sidecar holds a raw copy. A table written with one vector per page (arXiv 2608.05441) doesn't need one, and the reader can find that out from the page index.

## Filters

| Way | Who | Trouble |
|---|---|---|
| Search, then filter | ClickHouse by default | Gives fewer than k rows, or none |
| Filter first, then mask rows in the lists | Lance, StarRocks, Milvus | Reads the filter's columns for the whole table |
| Filter first, then an exact search of what is left | SIEVE, StarRocks, Lance | Slow when much is left |
| Skip lists without a match | turbopuffer, Curator | Needs an index of the column by list |

What we take:

1. The filter runs first, through the scanner that prunes files, row groups and pages already.
2. If few rows pass, they are searched exactly. StarRocks does so when they number at most `LIMIT` × a factor, or 1% of the rows. We decide by estimated bytes, since that is what a scan costs here.
3. Otherwise the rows that pass are a mask over the lists, and more lists are probed: Lance scales their number by k divided by the filter's pass rate.
4. If fewer than k rows come out, probing goes on until k are found or no list is left. DuckIR does this in rounds.

A filter on partition or file columns alone can be applied from the list of covered files, without reading a row.

## Where the index lives

| Place | Any catalog | One index over many files | Problem |
|---|---|---|---|
| **Puffin, in the `statistics` list** (chosen) | Yes | Yes | One file per snapshot. Entries can be replaced or expire |
| Puffin, named in a table property | Yes | Yes | Iceberg's orphan cleanup deletes it |
| In each Parquet file, before the footer (arXiv 2608.05441) | Yes | No | Data files must be rewritten, and there is one index per file |
| Iceberg's proposed index metadata (PR 16961) | Needs new REST routes (PR 16963) | Yes | A draft. Only type `scalar`. An index must hold exactly one snapshot's live rows |
| A second table with lists as partitions | Yes | Yes | Two tables to keep in step. Any engine can read it, but Parquet pages are a poor fit for reading ranges of codes |
| A store of its own (Lance, turbopuffer, Milvus) | n/a | Yes | A second system, and a second copy of everything |

Puffin isn't perfect. Its files aren't meant for gigabytes, and nothing in the specification describes an index. It was chosen since it is the only place that every catalog accepts today, that Iceberg's own cleanup respects, and that needs no change to data files. If PR 16961 gains a vector type, the blobs can move there unchanged.

**Registration**, agreed with the full-text work, whose [document](full-text-search.md#where-the-index-lives) has the reasons:

- A reader takes the union of our blobs over all statistics entries, whatever their snapshot, and matches coverage by data file path.
- A snapshot has one statistics file. Small blobs that are there already are carried over. A vector index is never copied to make room: an empty `replace` snapshot gives a free place instead. arXiv 2606.04196 also binds its index with a commit that changes no data.
- Each blob's `offset` and `length` are in its properties, so the Puffin footer needn't be read.
- Expiring a snapshot drops its entry, so a refresh registers older parts again.

If another engine replaces our entry, searches get slower until the index is refreshed. They never get wrong.

## Layout

Blobs are uncompressed so that ranges inside them can be read. Each has checksums of its own.

1. **Head**, read first and cached: format version and required features, column, dimensions, metric, bits, rotation, covered files with their row counts, then 8-bit centroids and each list's place, length, row count and checksum.
2. **Lists**: for each list, all its codes, then their factors, then row addresses, side by side so that one request takes a list. Lists that are near each other are stored near each other, so that neighbours join into one request.
3. **Raw vectors**, optional: fixed stride, in list order of the first copy. A second copy points to the same place.

A row's address is the file's number in the head's list and its zero-based position in that file. A search reads the head, then its lists, then its candidates: three rounds cold, two once the head is cached.

Deliberate differences from the sources:

- SPANN keeps whole vectors in its lists. We keep codes there and vectors apart, since bytes are what clusters waste.
- Two copies at most, where SPANN allows eight. More copies help without a cache and hurt with one (arXiv 2511.14748), and Elasticsearch uses one extra as well.
- turbopuffer and Elasticsearch have trees of centroids. Ours are flat until they outgrow a few megabytes.
- ClickHouse's open pull request reads exact vectors from the column. Its own column files allow that. Parquet's pages don't.

## Upkeep: appends, deletes, compaction

| Event | What happens |
|---|---|
| Append | The new files are uncovered and are scanned. A refresh gives them a small index of their own, with the same centroids while those still fit |
| Row deleted | Deletion vectors and delete files mask rows when lists are read. The index doesn't change |
| Row updated | A delete and an append |
| Data file gone after compaction or overwrite | Its rows in the index are ignored. The new file is uncovered |
| Many small indexes | They are merged. With the same centroids, lists are joined without reading a vector |
| Many dead rows, or lists far from even | Rebuild |

Parts that share centroids behave like one index in the table above, not like one index per file, because one choice of lists serves them all. This is why a refresh should keep the centroids. The cost is drift, and it is watched by comparing the mean distance of new rows to their centroid with that of the rows that made them.

SPFresh changes lists in place instead: it splits those that are too long, merges short ones, and reassigns rows near a split, for 0.4% of inserts. That fits a service with a log. Immutable files on a lake would be rewritten for it. Quake adds a warning: splits that aren't checked for benefit first took recall from 90.5 to 66.2%.

## SQL

- Exact: `array_distance` or `list_distance`, `<->`, `array_cosine_distance` and `<=>`, `array_inner_product` and `array_negative_inner_product`. Names, types and errors follow DuckDB 2.0.1. Checked there: a null inside a vector and vectors of different lengths are errors, a null vector gives null, and a zero vector has a cosine distance of NaN.
- Approximate: the same functions with `approx_` in front, as StarRocks has them. Only `ORDER BY approx_…(column, constant) LIMIT k` uses an index. Without an index they are exact.
- ClickHouse and DuckDB use an index for the plain functions when one exists, so creating an index changes answers. We don't, on purpose.
- `CREATE INDEX` on a column of `list<float>` or `list<double>`. Iceberg has no vector type yet: `vector(E, D)` is a proposal for version 4 (issue 18297).

## Search by text and vector together

Two lists of results have to become one:

- **Reciprocal rank fusion** adds 1 / (60 + rank). It needs no tuning, which is why most engines have it. It isn't safe, though: arXiv 2508.01405 finds that a weak list can pull the result below the better list alone.
- **A weighted sum of scores** is better when it is tuned, and needs scores on one scale.
- **Exact re-ranking** of the union by one measure avoids the question where one measure exists.

SQL can express all of these with two subqueries, `rank()` and a join. So we make sure that such queries plan well before adding a function for one of them.

## Safeguards

| # | Trap | Seen in | Guard |
|---|---|---|---|
| V1 | Pruning by RaBitQ's error width drops true results, and the top 10 changes with k | Lance 10778, 10779 | A fixed number of candidates is ranked exactly |
| V2 | A row found through two copies keeps the first score seen, not the best | Elasticsearch 164853 | Candidates are made unique by row, best score kept |
| V3 | An index that was redefined still uses the old metric | ClickHouse 134596 | Metric, dimensions and version are read from the head, and a mismatch means scan |
| V4 | Fewer than k rows after a filter | ClickHouse; StarRocks has a fallback that is off by default | Keep probing until k are found or the lists run out |
| V5 | Wrong or missing neighbours when an index spans several blocks of rows | ClickHouse 128589 | Tests that compare each index with the exact answer, with all lists probed |
| V6 | `LIMIT` plus `OFFSET` overflows and gives nothing | ClickHouse 117723 | Checked addition; the index looks for both together |
| V7 | 16-bit sums overflow above about 1,500 dimensions | Lance 9280 | Wider sums, and tests at 2,048 and 4,096 dimensions |
| V8 | Rows point to old places after compaction | Lance 7216 | Coverage by path. Data files never change |
| V9 | Lists built with different settings are merged | Lance 11462 merges only equal settings | Same rule |
| V10 | Results differ between runs or replicas | ClickHouse 104867 | Fixed seed for the rotation and the clusters. Ties go by file and row |
| V11 | The index is ignored with `DISTINCT` or a second sort key | ClickHouse 111343, 104611 | `EXPLAIN` says whether an index is used and why not |
| V12 | Zero vectors, NaN, and rows equal to their centroid divide by zero | RaBitQ's library treats zero differences apart | Rows without a finite code are listed separately and always compared exactly |
| V13 | The index doesn't cover the snapshot | StarRocks 79729 and Lakegres check it | Uncovered files are scanned |
| V14 | Recall looks fine in tests, and is poor for users' queries. Text-to-image queries lie far from the data | VIBE; Elasticsearch 166995 | Recall is measured with real queries, against the exact answer that we can always compute |
| V15 | A damaged index gives fewer rows and no error | Same as F7 in the full-text document | Checksums; places and sizes are checked before use |

## Engines and papers, one by one

### turbopuffer

- A tree of clusters after SPFresh, about 100 children a node. Upper levels stay in memory.
- 1-bit RaBitQ codes, with under 1% of rows ranked again.
- Aims at 90 to 95% recall@10, and measures it on 1% of live queries against the exact answer.
- Rows that aren't indexed yet are searched exhaustively, so a write can be found at once.
- Filter indexes are keyed by value and cluster, so clusters without a match are never read.

### SPANN

- Balanced hierarchical k-means, with centroids for 10 to 16% of the rows, kept in memory in a graph and tree index.
- A row is copied to every list within (1 + ε) of its nearest, at most 8, but not to lists that lie in nearly the same direction.
- Lists of 12 KB for bytes and 48 KB for floats. A query skips lists beyond (1 + ε₂): 0.6 for recall@1 and 7 for recall@10.
- Defaults in SPTAG's source: 8 copies, 3 pages a list, 64 lists searched.

### SPFresh

- Splits, merges and reassignment to the nearest 64 lists. Two conditions pick the few rows that may need to move.
- A version number per row, with a bit for deletion, makes old copies harmless.
- 0.4% of inserts cause rebalancing.

### SOAR

- The second list isn't the second-nearest. It minimises the new difference plus λ times its part along the first one, so that when the first list misleads a query, the second doesn't mislead it the same way.

### Quake

- Estimates recall from geometry while probing, and stops at the target. For 90% it reached 91.2% with 20.2 lists, and was 17 to 30% slower than an oracle.
- Changes to lists are kept only if a cost model says they pay.

### ClickHouse

Read at 278376f, plus open pull requests.

- Today: HNSW through usearch, one per part and in memory. Other filters run after it by default, so fewer rows than `LIMIT` can come out. It is used only when the distance function matches the index and `LIMIT` is at most 1,000, a setting. Exact ranking of its candidates is off by default.
- Open: a hierarchical `ivf` (134719 for CPUs, 133615 for GPUs). One tree of centroids serves the whole table, with about 64 children a node and a list per 1,024 rows. Parts share it. Codes have 4 bits, and exact distances come from the column.
- Their numbers for 10 million rows of 96 dimensions at 64 lists: .964 recall, 15.7 ms, 4.6 MiB of codes and 3.9 MiB of candidates, against 136 MiB for the vectors of the same rows. Retraining isn't done.

### Lance and LanceDB

Read at 7d10b0b.

- IVF with RaBitQ, 5 bits by default (8936). The sign bits and the rest are read apart.
- One list's columns are stored together, so that a list takes one request (12147).
- Appended rows are scanned by default, and `fast_search` leaves them out.
- The number of lists probed is calibrated for each metric and k, and grows as a filter gets narrower. When a filter leaves few rows that lie together, they are read exactly (12696).

### Elasticsearch DiskBBQ

- Hierarchical k-means, SOAR copies, 1-bit codes, quantized centroids and at most two levels of them.
- The recall it predicts for 1 bit was too low (166995), and real queries turned out easier than documents used as queries.

### Lucene

Read at 022ac71. HNSW with scalar codes whose ranges are optimised for each vector. No cluster index in the core files that we listed.

### StarRocks

Read at 65f45fb.

- HNSW or IVFPQ per segment, built in the background.
- Separate `approx_*` functions, and exact ones that never touch the index.
- No index below 10,000 rows. Exact when a filter leaves few.
- For Paimon tables it checks that the index covers the snapshot (79729).

### Milvus

- Clusters with RaBitQ codes and a refining step in 8 bits. The figures are in [Codes and re-ranking](#codes-and-re-ranking). From its blog; the source wasn't read.

### DuckDB

- Exact functions in the core. `vss` (read at 0583923) adds HNSW over fixed-size arrays. It is experimental, wants the whole index in memory, and builds a bitmap over all rows for a filter.
- **DuckIR** (arXiv 2612.21906) puts a cluster index in each row group. Without a filter it loses 10 to 60% of throughput. With a selective one it is 5 to 6 times faster, since whole row groups are skipped. It suggests sidecars or indexes inside the file for lakes.

### Papers on lakes

- **arXiv 2606.04196** proposes a graph with product codes in Puffin. All its performance numbers are projections.
- **arXiv 2608.05441** appends clusters to each Parquet file and writes one vector per page. On 11.5 million rows of 768 dimensions the median was 668 ms warm, against 21 s for the exact scan. Files without an index are scanned.
- **Lakegres** on Hudi and Iceberg, by its vendor: 1 billion rows of 768 dimensions, 4-bit RaBitQ, 256 lists, .927 recall, 79 ms warm and 1,059 ms cold at the median.

### Iceberg

- PR 16961, open: metadata for secondary indexes, apart from the table's. An index is an extract of one snapshot, sorted by key, in Parquet, Avro or ORC. Only `scalar` is defined.
- PR 16963, open: REST routes for them.
- PR 18416, closed, and issue 18297: a `vector(E, D)` type for version 4, stored as a fixed-size vector in Parquet.
- A proposal on the developers' list describes index blobs in Puffin with namespaced types, per file, and what compaction does with them.

## What the built index does

The same 1 million vectors, from SQL: `CREATE INDEX` with 2,048 lists, then 100 queries for 10 rows each, on 4 cores and a
local disk. An exact search takes 1,300 ms. Making the index takes 110 s and 3.3 GB, of which 0.2 GB are codes.

| Lists looked at | Recall@10 | Worst query | Median | 95th percentile |
|---|---|---|---|---|
| 16 | .936 | .5 | 34 ms | 44 ms |
| 32, the default | .974 | .7 | 39 ms | 53 ms |
| 64 | .990 | .7 | 49 ms | 68 ms |
| 128 | .998 | .8 | 71 ms | 99 ms |
| all | 1.000 | 1.0 | 535 ms | 682 ms |

This is what the measurements above predicted for second copies and 1-bit codes together (.973 with 32 lists). With all lists
nothing is lost, so 100 candidates are enough for 10 rows on this data. On simulated S3 with 30 ms before each answer and
90 MB/s a connection, one such search takes 0.39 s and 12.8 MB, and an exact one 3.7 s and 2,865 MB. These
queries come from the same model as the data.

With a filter, for 60 of the queries, from the default of 32 lists:

| Filter | Rows left | Recall@10 | Worst query | Median | Exact, median |
|---|---|---|---|---|---|
| `id % 2 = 0` | 50% | .992 | .9 | 71 ms | 1,153 ms |
| `id % 10 = 3` | 10% | .983 | .9 | 62 ms | 1,167 ms |
| `id < 100000` | 10%, side by side | .985 | .8 | 34 ms | 398 ms |
| `id % 100 = 7` | 1% | .980 | .8 | 80 ms | 1,260 ms |
| `id % 1000 = 7` | 0.1% | 1.000 | 1.0 | 44 ms | 1,227 ms |

More lists are looked at the fewer rows are left. Without that, the 10% and 3% filters found .940 and .910 (50 queries).

That number of lists supposes that the rows left are spread evenly. A filter that keeps the 1% of rows most like one row
(`tests/vector/region.py`) puts them in clusters far from most queries, and found .915. So a search also counts the rows
left that it comes by, and looks at twice as many lists while those are fewer than an even spread would give. Then it finds
.970 (20 queries), in 384 ms instead of 358; most of both is reading a filter of 10,000 numbers and finding their rows.

Deleted rows used to be ranked like others and dropped afterwards, so they took places among the 100 candidates. Now a
search leaves them out as it does those that a filter drops, with 32 lists and 20 queries:

| Rows deleted, of 1 million | Recall@10 before | Now | Median before | Now |
|---|---|---|---|---|
| 50% (`id % 2 <> 0`) | .975 | .990 | 40 ms | 41 ms |
| 90% (`id % 10 <> 0`) | .920 | 1.000 | 56 ms | 50 ms |

An exact search of these tables takes 1.1 s. Equality deletes aren't known before the rows are read, so rows that these take
away still have places.

A second set, 500,000 OpenAI vectors of 1,536 floats, also with 100 queries: 32 lists find .989 in 39 ms, 128 find .996 in
69 ms, and an exact search takes 1,139 ms. With `id % 10 = 3`, 32 lists find .986 in 63 ms (50 queries).

Queries unlike the first set's data are harder, as the literature says. Of 100 each:

| Queries | 32 lists | 128 lists | 512 lists |
|---|---|---|---|
| Two real ones added | .922 | .994 | .999 |
| A real one plus a random direction of the same length | .883 | .935 | .950 |
| A random direction | .195 | .287 | .325 |

For the last two even all lists find only .953 and .312: the right rows are looked at, but aren't among the 100 whose exact
distance is measured. RaBitQ's answer, which we lack, is to measure every row whose bound allows it to be among the nearest. From a random
direction all rows are about equally far, so that its nearest mean little.

## Build order

Each step works from SQL and lands on its own.

1. Exact distance functions with SIMD, checked against DuckDB.
2. Exact top-k that reads only the vector column first.
3. Vectors straight from Parquet pages to the kernels, without passing through a nested value.
4. k-means and RaBitQ in Blood, checked against the numbers above.
5. `CREATE INDEX`: head, lists and raw vectors in Puffin, registered in `statistics`.
6. Approximate search with uncovered files, deletes and filters.
7. Refresh and merge.
8. Reports of recall, bytes and rounds beside every time, on this set and on one with queries unlike its data.

The test that matters most: with every list probed and every candidate ranked again, the index must give exactly the exact answer.

## What was not checked

- k other than 10, more than 1 million rows, and real queries of another kind than the data, such as text against images.
- Milvus' own source. LanceDB's article on RaBitQ and SOAR's own experiments were cut short when we fetched them.
- Quickwit: we found nothing about vector search. Amazon's S3 Vectors, DARTH and QASP: only search results were seen.
- arXiv 2210.11934 on fusing text and vector results: found, not read.
- The Parquet developers' discussion of vector pages: only one reply was seen, which suggests pages of 100 KB or more.
- Why Iceberg's PR 18416 was closed.
- Web pages and papers were mostly read through a tool that summarises them, so a detail may be off. Source code, pull requests and issues were read directly.

## Sources

**Papers.** [SPANN](https://arxiv.org/abs/2111.08566) · [SPFresh](https://arxiv.org/abs/2410.14452) · [SOAR](https://arxiv.org/abs/2404.00774) · [Quake](https://arxiv.org/abs/2506.03437) · [SPANN and DiskANN on remote storage](https://arxiv.org/abs/2511.14748) · [RaBitQ and TurboQuant](https://arxiv.org/abs/2604.19528) · [DuckIR](https://arxiv.org/abs/2612.21906) · [Curator](https://arxiv.org/abs/2601.01291) · [VIBE](https://arxiv.org/abs/2505.17810) · [Hybrid search](https://arxiv.org/abs/2508.01405) · [Vector index in Puffin](https://arxiv.org/abs/2606.04196) · [Vector index in Parquet](https://arxiv.org/abs/2608.05441)

**Source code.** [Lance](https://github.com/lance-format/lance) · [RaBitQ library](https://github.com/VectorDB-NTU/rabitq-library) · [SPTAG](https://github.com/microsoft/sptag) · [ClickHouse](https://github.com/ClickHouse/ClickHouse) · [Lucene](https://github.com/apache/lucene) · [StarRocks](https://github.com/StarRocks/starrocks) · [DuckDB vss](https://github.com/duckdb/duckdb-vss) · [Iceberg](https://github.com/apache/iceberg)

**ClickHouse.** [134719](https://github.com/ClickHouse/ClickHouse/pull/134719) · [133615](https://github.com/ClickHouse/ClickHouse/pull/133615) · [134596](https://github.com/ClickHouse/ClickHouse/issues/134596) · [128589](https://github.com/ClickHouse/ClickHouse/issues/128589) · [117723](https://github.com/ClickHouse/ClickHouse/issues/117723) · [104867](https://github.com/ClickHouse/ClickHouse/issues/104867) · [111343](https://github.com/ClickHouse/ClickHouse/issues/111343) · [104611](https://github.com/ClickHouse/ClickHouse/issues/104611)

**Lance.** [8936](https://github.com/lance-format/lance/pull/8936) · [10778](https://github.com/lance-format/lance/issues/10778) · [10779](https://github.com/lance-format/lance/pull/10779) · [9280](https://github.com/lance-format/lance/pull/9280) · [7216](https://github.com/lance-format/lance/pull/7216) · [11462](https://github.com/lance-format/lance/pull/11462) · [12147](https://github.com/lance-format/lance/pull/12147) · [12696](https://github.com/lance-format/lance/pull/12696)

**Elasticsearch and StarRocks.** [Elasticsearch 164853](https://github.com/elastic/elasticsearch/issues/164853) · [Elasticsearch 166995](https://github.com/elastic/elasticsearch/issues/166995) · [StarRocks 79729](https://github.com/StarRocks/starrocks/pull/79729)

**Iceberg.** [16961](https://github.com/apache/iceberg/pull/16961) · [16963](https://github.com/apache/iceberg/pull/16963) · [18416](https://github.com/apache/iceberg/pull/18416) · [18297](https://github.com/apache/iceberg/issues/18297) · [Puffin specification](https://iceberg.apache.org/puffin-spec/)

**Others.** [turbopuffer's articles](https://turbopuffer.com/blog) and [concepts](https://turbopuffer.com/docs/concepts) · [Data: VectorDBBench](https://github.com/zilliztech/VectorDBBench)
