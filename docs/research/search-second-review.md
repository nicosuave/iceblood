# Full-text and vector search, second review

As of 24 December 2026. A review of what `CREATE INDEX .. USING text` and `USING ivf` do, against engines that search on object storage: Tantivy and Quickwit, Lucene, Elasticsearch, turbopuffer, Lance, ClickHouse, Doris, Milvus, and papers of 2026. The first write-ups, [full-text search](full-text-search.md) and [vector search](vector-search.md), explain the design and remain valid except for the [corrections](#corrections) below. Status per technique: [research.md](../research.md#search-second-review).

**In short**

- **Vector search spends requests, not bytes.** A top 10 over 1 million vectors takes about 131 requests after the head. Numbering clusters along a nearest-neighbour path and storing raw vectors by cluster reduces that to about 86 with the same recall. The first half needs no format change.
- **A fixed 100 re-ranked candidates is too many for easy queries and too few for hard ones.** RaBitQ's error bound asks for 37 on average for queries like the data, and 200 for queries unlike it, where it recovers 2 to 4 points of recall.
- **BM25 block bounds are too loose to skip anything.** For the word `the`, every block reaches the bar, and 0.05% would with the bound that Lucene stores.
- **A ranking reads the length of every text in the table.** That is 4 MB at 4 million rows and grows linearly.
- **Index maintenance re-reads source data** where Doris, ClickHouse and Lance merge postings by renumbering rows.
- **Missing features:** hybrid ranking in one function, indexed `LIKE` and regular expressions, prefix and fuzzy terms, ranking over several columns. *Built since:* see T13, SV9, SV10 and SV14 in [research.md](../research.md).

**Contents**

- [Ranking](#ranking)
- [Vector index layout](#vector-index-layout)
- [Search effort](#search-effort)
- [Filtered vector search](#filtered-vector-search)
- [BM25 rankings](#bm25-rankings)
- [Index maintenance](#index-maintenance)
- [Hybrid ranking](#hybrid-ranking)
- [Missing text features](#missing-text-features)
- [Not worth doing](#not-worth-doing)
- [Safeguards](#safeguards)
- [Corrections](#corrections)
- [Limits](#limits)

**How to read it.** *Measured* means simulated here in Python with the scripts named beside the numbers, on VectorDBBench's Cohere set (1,000,000 vectors of 768 floats) and 4,000,000 Hacker News comments. These are models of our layout: they count requests and bytes, not latency, and iceblood itself wasn't changed or timed. All other speedups are the authors' own. Mechanisms were read in the source at these commits:

| Project | Commit |
|---|---|
| iceblood | `9c26148` |
| Lance | `d3c762ad` |
| Elasticsearch | `fc3eecea` |
| Lucene | `022ac716` |
| ClickHouse | `b011316d` |
| Doris | `5bfc9920` |
| Quickwit | `25ab8423` |
| Tantivy | `472077ab` |
| Milvus (configuration only) | `5aaba0b2` |

turbopuffer is closed source; what is said of it comes from its blog, documentation and changelog.

## Ranking

By expected gain for tables on object storage. *Format* says what an index file needs.

| # | Change | Expected gain | Format | Evidence |
|---|---|---|---|---|
| 1 | Number clusters along a nearest-neighbour path | List requests 31 to 17, same bytes | None | Measured |
| 2 | Store competitive (count, length) pairs per posting block | Common words: 100% of blocks scored falls towards 0.05%. Precondition for skipping reads | New text version | Measured, one word |
| 3 | Store raw vectors by cluster | Re-ranking requests 100 to 70, bytes 0.31 to 1.07 MB | New vector feature bit | Measured |
| 4 | Choose the number of re-ranked rows by RaBitQ's bound | 37 instead of 100 vectors on easy queries, +2 to 4 points of recall on hard ones | None | Measured |
| 5 | Read text lengths and common words' lists only where candidates are | Nothing at 4 million rows, required from tens of millions | Checksums per block for lists; block offsets for lengths | Measured bytes, extrapolated |
| 6 | Merge postings and lists by renumbering rows | No tokenizing, clustering or source reads when parts are joined | None | Doris, ClickHouse, Lance |
| 7 | Number of clusters calibrated per index, for a recall target | Half the bytes on small tables, a known recall on large ones | Calibration in the head | Measured need, authors' method |
| 8 | Weighted fusion as a SQL function | Ranking quality; no I/O | None | Authors' |
| 9 | Values of a filter column per cluster | Clusters without a match aren't read | New blob | turbopuffer, closed source |
| 10 | Centroids once per index instead of once per part | 15.5 MB per further part at 20,000 clusters of 768 dimensions | New blob | Arithmetic |
| 11 | Dictionary automaton for `LIKE` and regular expressions | Scans become index lookups | None for whole-word dictionaries | ClickHouse |

2 and 3 change what an index file holds, so they belong in one release, after which `REINDEX` rewrites an index once. 1 and 4 can go first.

## Vector index layout

A search reads the head, then the lists of 32 clusters, then the raw vectors of 100 candidates. Reads less than 64 KB apart join into one request.

**Measured** with `tests/vector/measure_layout.py`, 100 queries, 2,000 clusters, two copies of each row, 32 clusters read:

| Layout | Requests | MB |
|---|---:|---:|
| Lists by cluster id (at the time of the review) | 31.2 | 5.70 |
| Lists along the path | 16.9 | 5.70 |
| Lists along the path, gaps of 512 KB | 13.6 | 6.50 |
| 100 raw vectors by row (now) | 99.9 | 0.31 |
| 100 raw vectors by cluster | 69.5 | 1.07 |
| 100 raw vectors by cluster, along the path | 69.5 | 1.07 |
| The same, gaps of 512 KB | 31.3 | 9.17 |

- **Path order.** `Builder.finish` (`pkg/vector/part.blood`) writes lists by cluster id, and ids come from the order of the training sample. Neighbouring ids are unrelated clusters, so nothing coalesces. The path starts at any centroid and goes on to the nearest one not visited yet. The head stores only counts, in id order, so renumbering the centroids after k-means is enough: readers don't change. An existing index gets it when its clusters are trained again. Training takes O(k²) distances once, 4 million for 2,000 clusters. *Built since:* 197 to 169 requests for a whole query in iceblood, see SV1.
- **Source.** [RemoteANN](https://arxiv.org/abs/2610.25172) orders lists this way and merges ranges by dynamic programming under a byte budget. Its authors report 80 to 25.5 requests on SIFT from the order alone, and 18.5, 12.0 and 146.5 requests at 97% recall where Lance's RaBitQ index needs 97.1, 57.7 and 810.2. Their index is static, without filters or deletes. Lance [#12396](https://github.com/lance-format/lance/pull/12396) also places a partition's pages together.
- **Raw vectors by cluster.** They are now at `row × stride`. By cluster, an entry must name the vector's place besides its row. That is 4 bytes more for an entry of 108 bytes, about 4%, which the table doesn't include. *Built since, measured and left out:* a top 10 takes 103.8 requests instead of 113.5, but a filter on rows that lie side by side in the table takes 648 instead of 36, see SV2.
- **What it is worth.** The rounds stay the same, so latency falls only where requests queue for connections. Requests are what S3 charges and limits: at 5,500 GETs a second per prefix, the 195 requests of row N6 allow 28 searches a second, by arithmetic.

**Wider codes.** Recall@10 with 32 clusters, which hold .976 of the true neighbours:

| Codes | Alone | With exact re-ranking |
|---|---:|---:|
| 1 bit | .813 | .965 with 30 rows, .976 with 100 |
| 4 bits | .949 | .976 with 20 |
| 6 bits | .969 | .976 with 20 |
| 8 bits | .972 | .976 with 20 |

RemoteANN keeps 1-bit codes in memory and reads only 8-bit suffixes. Storing 1 and 8 bits together would drop the third round here, at 46 MB in 18 requests. That is too much for a cold search. It becomes attractive only with 1-bit codes cached in memory, as a mode for `iceblood serve`. Lance's multi-bit codes ([bq/prune.rs](https://github.com/lance-format/lance/blob/d3c762ad143bba052345ac46002ceac81232a319/rust/lance-index/src/vector/bq/prune.rs)) check the wide part only for rows that pass the 1-bit bound, "typically well under 1%".

**Centroids.** Every part's head repeats all centroids at 8 bits. A cold search with several parts reads them once per part, and scans them flat. turbopuffer uses a tree with about 100 children a node. At today's sizes one shared blob for all parts is enough. A tree starts to pay at tens of thousands of clusters.

## Search effort

**Clusters to read.** `tests/vector/measure_probes.py`, 300 queries, clusters by our formula, `min(2√rows, rows/200)`:

| Rows | Clusters | Reached by 16 | by 32 | by 64 | Needed for .97 | Rows read by 32 |
|---:|---:|---:|---:|---:|---:|---:|
| 50,000 | 250 | .975 | .992 | .999 | 15 | 18,304 |
| 200,000 | 894 | .941 | .979 | .994 | 27 | 21,116 |
| 1,000,000 | 2,000 | .949 | .976 | .991 | 27 | 51,185 |

A fixed 32 reads twice what a small table needs and leaves little margin at a million rows. The need grows slowly with size; beyond a million it wasn't measured. The largest list has five times the median's rows (4,695 against 936), so the cost of 32 lists varies too.

- **Elasticsearch** ([diskbbq](https://github.com/elastic/elasticsearch/tree/fc3eecea2f9a9c324a741b4b89260b816c888b69/server/src/main/java/org/elasticsearch/index/codec/vectors/diskbbq)) budgets a share of the vectors, not a number of lists: about 10% at 100,000, 4.5% at a million and 2 to 3% at 5 to 10 million. When it merges at least 10,000 vectors it can calibrate encoding and oversampling (1.25 to 3) for an expected recall of .9 and store the result with the segment.
- **[QASP](https://arxiv.org/abs/2607.29606)** predicts the number per query. The authors get 80.0% of queries over 90% recall instead of 72.2%. It needs up to 1,000 labelled queries, and a model from other data can fail badly.
- **Recommendation.** Calibrate when clusters are trained. Exact neighbours of a few hundred held-out rows are cheap there, and the head can keep a small table from recall target to share of rows. Stored rows used as queries flatter the index, because real queries lie further away, so the target needs a margin.

**Built since: a number per query.** `tests/vector/measure_reach.py` compares a fixed 32 with every list whose centroid is at most 1.12 times as far from the query as the nearest, at least 24 and at most 64. Share of the 10 nearest in the lists read, and rows read:

| Data | Rows | 32 lists | | Per query | | Queries plus noise, 32 lists | Per query |
|---|---:|---:|---:|---:|---:|---:|---:|
| OpenAI, 1,536 dimensions | 50,000 | .994 | 14,504 | .995 | 14,408 | .980 | .996 |
| GIST, 960 | 100,000 | .986 | 20,744 | .981 | 17,020 | .985 | .998 |
| GloVe, 200 | 100,000 | .865 | 13,854 | .917 | 21,689 | .735 | .849 |
| SIFT, 128 | 500,000 | .993 | 24,473 | .986 | 18,724 | .965 | .993 |

A query near the data has few lists within reach. One unlike the data is about as far from every centroid and gets 60 or more. GloVe has no clear clusters, so its own queries behave like that. The gain comes where recall is low, and SIFT and GIST give up .005 to .007 for a fifth fewer rows.

Calibration per index was simulated too. The 10 nearest of 400 held-out rows of the Cohere set are reached to .97 with 16, 25 and 25 lists at 50,000, 200,000 and 1 million rows, where real queries need 15, 24 and 27, so stored rows hardly flatter the index there. Queries plus noise need 28, 65 and 62, which no calibration on stored rows shows. That is why the query decides. In iceblood, 1 million vectors on simulated S3, 100 queries: see SV4.

**Rows to re-rank.** `tests/vector/measure_bound.py`, 40 queries like the data and 40 unlike it (a query plus a random direction of its length). The bound reads batches of 20 in order of their lower bound and stops when the next lower bound exceeds the tenth exact distance.

| | Like the data: rows | Recall | Unlike: rows | Recall |
|---|---:|---:|---:|---:|
| Fixed 30 | 30 | .9600 | 30 | .7925 |
| Fixed 100 (now) | 100 | .9775 | 100 | .8950 |
| Fixed 300 | 300 | .9775 | 300 | .9300 |
| Bound, 1.9 deviations | 37 | .9725 | 200 | .9375 |
| Bound, 3.0 deviations | 62 | .9775 | 678 | .9375 |
| Every row of the lists | | .9775 | | .9375 |

With clusters from another training run, recall on unlike queries was .9200 against .8975, so the gain there is 2 to 4 points; 40 queries don't fix it better.

Batches of 20 would cost a round each. A better shape on S3: one batch of all rows whose lower bound is below the tenth smallest upper bound, with a minimum of 30 and a cap, then one more batch if the exact distances leave rows open. That variant wasn't measured. *Built since,* see SV3: at 1.5 deviations one batch ranks 44 rows at the recall of 100, and 175 at .930 for unlike queries, where 100 give .905 (60 queries each). The remaining loss on unlike queries is in the lists: more clusters are needed there, not more candidates.

**Kernels.** Codes were summed by byte lookups when this was written; popcounts over a query of 4 bits or more replaced them (row N5). Lance, Lucene and the authors' [library](https://github.com/VectorDB-NTU/RaBitQ-Library) pack them for `pshufb`. turbopuffer reports about 5% end to end from `VPOPCNTDQ`. For cold searches this ranks below everything else here.

## Filtered vector search

We first scan for the rows that pass, then search among those. The number of lists is 32 × (1 + h/2), where h is how often the rows were halved, or as many as should hold twice the candidates if that is more (`look_through` in `pkg/scan/nearest.blood`). It doubles while too few rows are found.

- **Lance** [#13505](https://github.com/lance-format/lance/pull/13505) spends what an unfiltered search for k/p neighbours would, where p is the share that passes, interpolated in log(k). Authors' numbers: at 0.1%, recall .491 to .914 with 17 to 170 partitions and 30 to 192 cold requests; at 1%, .751 to .927. [#13539](https://github.com/lance-format/lance/pull/13539) corrected it to count rows, not vectors. Ours is in the same range: 176 of 6,324 lists at 0.1% of 10 million rows, by arithmetic. So Lance's fix brings us nothing by itself. Our formula is a guess all the same, which a calibration would replace.
- **turbopuffer** keys its attribute index by value and cluster, with a summary per cluster, and claims at most two more round trips. For us that is a blob per filter column which maps a value to the clusters that contain it. The rest of the filter still needs our first scan. It pays for selective filters on low-cardinality columns that don't correlate with file order; where they do, Iceberg's partitions and statistics already prune.
- **IVF is the right family for this.** [arXiv 2602.11443](https://arxiv.org/abs/2602.11443) finds it more robust than graphs at 5% selectivity and below, and exact plans underused in pgvector. We already measure all rows that pass if they are few.
- **Distance ranges** (`WHERE distance < x`) must apply to exact distances. Lance [#13394](https://github.com/lance-format/lance/pull/13394) applied them to estimates and lost rows. Ours are exact.

## BM25 rankings

**Bounds.** A posting block stores its highest count and its shortest text (`pkg/fts/postings.blood`), usually of two different rows. The bound is the score of a short text that repeats the word often, which no row of the block has. **Measured** with `tests/fts/measure_bounds.py`, blocks of `the` that reach the bar of the top 10:

| Bound | Blocks |
|---|---:|
| Highest count with shortest text (now) | 100% |
| The block's true best score | 0.05% |

Lucene's [CompetitiveImpactAccumulator](https://github.com/apache/lucene/blob/022ac7163bb080fdbfd9a4c65c4a8d945444f00d/lucene/core/src/java/org/apache/lucene/codecs/CompetitiveImpactAccumulator.java) keeps every (count, length) pair that no other pair beats in both, per block and per 32 blocks. The bound is then exact for any average length. A block's true best score can't be stored instead, since it changes with the table's average length. Lance's `impact.rs` does the same with a second level of 32 blocks. Lucene rounds lengths to one byte, which limits the pairs. We have exact lengths: round them *down* for the pairs so that a bound stays a bound.

The size was the open question. A directory entry grows by the pairs beyond the first, and blocks of common words have several. Built since, with exact lengths: the index of 4 million comments grows from 481 to 493 MB, and the top 10 for `the` takes 8.9 ms instead of 16.7, with 3% of the blocks unpacked. `the best database` stays at 12 ms, as its rarer words have to be read in most windows.

**What a ranking reads.** `scan/best.blood` reads the rows and counts of every word whole, plus all pieces of the lengths. MAXSCORE saves computation, not I/O.

| Query | All lists, KB | Lists that must be whole | Others, only at candidates |
|---|---:|---:|---:|
| `the best database` | 2,681 | 33 | 988 |
| `how to learn rust` | 2,722 | 36 | 1,355 |
| `python async performance` | 127 | 67 | 51 |
| `what is the best way to store time series data` | 8,143 | 415 | 7,728 |

- **Parts of a list** can't be read with today's format: one checksum covers a list's directory and all its rows, and another all its counts (`pkg/fts/build.blood`), so nothing read alone could be verified. It takes a checksum for each block, or for groups of them, and so a feature bit.
- At 4 million rows the best case saves about 1.7 MB and costs a round. Not worth it. At 100 million rows it would be 25 times that, if lists grow in proportion.
- **Lengths** take about a byte per row and are read for every ranking: 4 MB here, about 1 GB at a billion rows, by arithmetic. `the best database` needs those of fewer than 30,000 of 4 million rows. Blocks of 128 lengths are packed at varying widths, so reading some of them needs their offsets in the head or a fixed width per piece. Built since for rare words, by whole pieces of 65,536 rows (SV6).
- **Final read.** The chosen rows are read from the table and scored again. [Lance's format](https://github.com/lance-format/lance/blob/d3c762ad143bba052345ac46002ceac81232a319/docs/src/format/index/scalar/fts.md) allows covering columns in the index, so that a top 10 needs no table read.
- **Between parts**, a score floor found in one prunes the others. Lance added that in [#13410](https://github.com/lance-format/lance/pull/13410), lowered by one step of the float so that ties survive. `scan/best.blood` already does it, with a margin. Whole parts can't be skipped before they are read, as Lance does since [#13905](https://github.com/lance-format/lance/pull/13905): a dictionary entry has no bound, and the pairs are in the list. **Measured** what a stored bound for each word and part would spare if even the final bar were known at the start: over 2 million made-up texts whose rarer words come and go with time, in 8 parts, nothing for eight of nine queries and 2 of 8 parts (0.6 of 2.3 MB) for one; in 2 parts nothing. Every part has some short text that could reach the bar. Parts without any of the words are already skipped, as the dictionary tells. So it isn't built.
- **Absent words.** Quickwit [#6915](https://github.com/quickwit-oss/quickwit/pull/6915) caches that a split lacks a term. Splits never change, so the entry never expires and serves every query with that term. Our parts are as immutable. This fits row T16.

## Index maintenance

| | Merge of text indexes | Merge of vector indexes |
|---|---|---|
| Doris | Posting runs merged through a row-id map, within a memory budget of 32 MiB | |
| ClickHouse | `MergeTextIndexesTask` renumbers rows by the part-offset map of the merge | |
| Lance | Remaps at compaction, or keeps a [fragment reuse index](https://github.com/lance-format/lance/blob/d3c762ad143bba052345ac46002ceac81232a319/docs/src/format/index/system/frag_reuse.md) that translates addresses at read time | The same |
| Elasticsearch | Lucene's segment merge | Dominant segment of 80% or more: its clusters are kept and the others inserted. Segments with 32 or more centroids: centroids combined, one assignment pass. Else a full rebuild |
| Milvus | | Single compaction once 20% of a segment is deleted |
| iceblood | Reads the texts again | Reads the vectors again, into the clusters that exist |

- **After compaction** iceblood knows which old row became which new one: U3 keeps that map until the commit. Passing it to the index update would allow renumbering of both kinds. Text needs no tokenizing. Vector codes stay valid as they are, since they depend only on the vector and the centroid. At the time of the review every compacted file was tokenized or encoded again. *Built since* for both, see SV7.
- **Bytes are not the argument.** Row T10 is right that the text index is about as large as the compressed texts (521 against 586 MB). CPU is, and for vectors bytes too: codes are 108 bytes per copy, the vector 3,072.
- **Safeguards in the sources.** Doris merges only if analyzer, positions and lengths are configured equally and otherwise rebuilds from rows; its row-id map is checked for shape, bounds, order and full coverage before use. ClickHouse rebuilds if a source part lacks a substream that the result needs. Rows must ascend after renumbering, or posting lists have to be sorted again: a sorted rewrite breaks that, a bin-packing one doesn't.
- **Dead rows.** Rows of files that are gone stay in a part until it is joined. The paper on [vector indexes in Puffin](https://arxiv.org/abs/2606.04196) rebuilds a shard over 20% dead rows, as Milvus does with a segment. We rewrite when most rows are gone.
- **Iceberg's index specification** ([#16961](https://github.com/apache/iceberg/pull/16961), [#16963](https://github.com/apache/iceberg/pull/16963)) is still a draft with key indexes only. As drafted, an index is bound to a snapshot and useless after compaction until rebuilt. Our coverage by data file path remains the better design.

## Hybrid ranking

There was no function that fuses a text and a vector ranking when this was written; `fuse(..)` was built since. SQL can express it with two subqueries, a full join and window functions.

| Engine | Methods |
|---|---|
| Lance `hybrid()` | Reciprocal rank fusion (k = 60, default), or min-max with `alpha` ([#12572](https://github.com/lance-format/lance/pull/12572)) |
| Elasticsearch | Rank fusion, or a linear retriever with `minmax` |
| turbopuffer | `rerank_by` on the server, rank fusion with weights |

**Which one.** [The Fusion Tax](https://arxiv.org/abs/2610.30612) compares them on BEIR. Min-max interpolation with 0.7 for the dense ranking beats the dense ranking alone on every corpus, by .0077 to .0506 nDCG@10, and a weight of .6 to .7 transfers between corpora. Rank fusion loses to dense alone on ArguAna (−.040), FiQA (−.018) and Quora (−.018), and wins on TREC-COVID (+.135) and NFCorpus (+.020). We read only part of that paper, and it is a single study.

**Recommendation.** A table function over two ranked inputs, min-max with a weight of 0.7 as the default and rank fusion as an option. Copy Lance's rules for the edge cases:

- All scores of one input equal: each counts 0.5.
- NULL and NaN add nothing.
- A row found by one input only gets that input's share.
- A weight of 0 keeps the other input's rows with a score of 0.
- Normalization covers the candidates of one ranking, so a score depends on how many were asked for. The number of candidates has to be an argument.

Both inputs should run concurrently and share the read of the final rows.

## Missing text features

| Feature | How others do it | For us |
|---|---|---|
| `LIKE '%x%'`, regular expressions | ClickHouse walks the sorted dictionary with an automaton and seeks past ranges that can't match (`TextIndexDictionaryDFA`). Lance has trigram bitmaps and an FM-index; [#13123](https://github.com/lance-format/lance/pull/13123) cut the latter's cold requests from 58,747 to 11,854 | Dictionary walk first: no new blob. A pattern that may span words needs the separators handled, or a scan. Always recheck on the text |
| Substrings across words | Sparse n-grams (ClickHouse; SereneDB reports 4.3 times fewer postings read than trigrams with a larger index); bigram bit vectors for logs, 2.1% of the data ([arXiv 2510.10348](https://arxiv.org/abs/2510.10348)) | A separate index kind, only if dictionary walks don't suffice |
| Prefix, also of the last word typed | Lance [#12853](https://github.com/lance-format/lance/pull/12853), Lucene | A dictionary range. Built since: `hasTokenPrefix` |
| Fuzzy words | Tantivy and Lucene: Levenshtein automaton over the dictionary | A walk over the dictionary blocks that can have such words. Built since: `hasTokenFuzzy` |
| Ranking over several columns | BM25F (`combined_fields` in Lance and Lucene) | Needs lengths and statistics per column, which each index has |
| Phrase with gaps, proximity | Lucene slop, Lance, turbopuffer | Positions suffice |
| Highlighting | turbopuffer, Tantivy | From the text of the ten rows |
| Accents folded | Lucene, Tantivy; Lance [#13671](https://github.com/lance-format/lance/pull/13671) for combining marks | A new word rule, so a new index option |

## Not worth doing

- **Reading block directories first to skip posting blocks**, with today's bounds. Measured: even if the bar were known in advance, 99.8 to 100% of the bytes stay needed for all seven queries, and 61 or 62 of 62 length pieces. It needs an extra round and saves nothing until the pairs exist.
- **8-bit codes read on every search**: 8 times the bytes to save one round.
- **An index per data file**: [arXiv 2608.05441](https://arxiv.org/abs/2608.05441) reports 668 ms warm at the median over 11.5 million rows.
- **Block-level gaps of 512 KB for lists**: 3 fewer requests for 14% more bytes. For raw vectors, 38 fewer for 8 MB more.
- **Dropping rows by RaBitQ's bound without ranking them exactly**, see Z2.

## Safeguards

F1 to F14 and V1 to V15 of the first write-ups still apply.

| # | Trap | Seen in | Guard |
|---|---|---|---|
| Z1 | A distance range applied to estimates drops true rows | Lance 13394 | Ranges apply to exact distances |
| Z2 | Pruning by the error bound loses true neighbours | Lance 10778, 10779 | The bound chooses how many rows are ranked, with a minimum. Fused multiply-add rounds bounds differently, so scalar and SIMD code must use the same operations |
| Z3 | A probe budget counts vectors where rows have several | Lance 13539 | Count distinct rows |
| Z4 | A shared score floor removes ties | Lance 13410 | Lower it by one float step, compare with ≥ |
| Z5 | Block bounds below a row's true score | Lance 13122, 13146 | Property test: bound ≥ score for every row, for random average lengths |
| Z6 | A row-id map with gaps or out of order corrupts postings | Doris `ValidatedRowIdConversion` | Validate the map, else rebuild |
| Z7 | Parts with different word rules or positions are merged | Doris, ClickHouse | Compare settings, else rebuild |
| Z8 | A second copy of a row uses the first score seen | Elasticsearch | Best score per row (V2) |
| Z9 | Narrow selections cause thousands of small reads | Quickwit 7149, 7170: a limit on requests per split | Cap requests, then widen the ranges |

## Corrections

- [vector-search.md](vector-search.md#layout) says that lists near each other are stored near each other, and that raw vectors are in list order. The code does neither: lists are by cluster id and vectors by row (row N6 says so for the vectors only).
- Guard V1 there, a fixed number of candidates, isn't the only safe rule. The bound may choose the number as long as every chosen row is ranked exactly.
- Row T9 calls the ranking block-max MAXSCORE. That is right for computation. With today's bounds, blocks of common words are rarely skipped, and all lists are read.

## Limits

- One vector set, one text set, English words only. Queries are few: 40 to 300 for vectors, seven for text.
- Requests and bytes are modelled from our formats. Posting sizes are estimated from bit widths. No latency was measured, simulated or real.
- Probe counts beyond 1 million rows, wider codes in our own encoding and the one-batch form of the bound are unmeasured.
- turbopuffer's claims can't be checked. The full text of DuckIR ([arXiv 2612.21906](https://arxiv.org/abs/2612.21906)) couldn't be fetched for this review; the first write-up covers it.
- Milvus was checked for its compaction defaults only. ParadeDB wasn't reviewed.
