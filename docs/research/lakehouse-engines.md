# Trino, Spark, Snowflake, BigQuery, Redshift and Dremio on Iceberg

As of 24 December 2026. How lakehouse engines prune, plan, filter at run time, cache and reuse results over remote Iceberg tables, and what iceblood lacks. Status per technique is in [research.md](../research.md#lakehouse-engines).

**In short**

- **Scans are not the gap.** iceblood's request scheduling is ahead of what Trino's source does: Trino reads merged ranges one at a time, when a decoder first needs them.
- **Reuse is the gap.** Snowflake, BigQuery, Redshift, Athena and Dremio all answer repeated queries without scanning. iceblood caches bytes and pages, but no results, partial aggregates or predicate outcomes. An Iceberg snapshot ID makes invalidation exact, which most of these engines can't rely on for their own external tables.
- **Partitioning isn't used by joins and aggregation.** Spark joins and aggregates partition by partition. In iceblood, a grouping with `count(DISTINCT)` on a table with 16 partitions peaked at 1.1 to 1.2 GB, and one partition alone at 82 MB.
- **Manifest sampling, Trino's current work, gains little here**, because our scan reuses the entries that statistics decoded.

Contents: [Ranking](#ranking) · [Result reuse](#result-reuse) · [Incremental aggregates](#incremental-aggregates-and-materialized-views) · [Partition-wise execution](#partition-wise-execution) · [Statistics](#statistics) · [Pruning](#pruning) · [Runtime filters](#runtime-filters) · [Execution on encoded data](#execution-on-encoded-data) · [Parquet and metadata I/O](#parquet-and-metadata-io) · [Traps](#correctness-traps) · [What was checked](#what-was-checked)

## Ranking

By expected gain on remote Iceberg tables. The order is a judgement; where iceblood was measured, the figure is given.

| | Technique | Source | Expected gain | Main risk |
|---:|---|---|---|---|
| 1 | Result cache keyed by plan and snapshot IDs | Dremio, Snowflake, BigQuery | Repeated queries need at most a metadata check. Hit rates reported: about 20% in the Redshift fleet, 10% to 50% per Dremio project | Volatile functions, settings that change answers, credentials |
| 2 | Partial aggregates kept per data file or partition, combined with the delta | BigQuery, Redshift, Dremio | Dashboards over append-only tables read only new files | Deletes, `MIN`/`MAX`, `DISTINCT`, outer joins |
| 3 | Joins and aggregation partition by partition | Spark | Memory falls to that of the partitions in flight. Measured for one of 16 partitions: 82 MB instead of 1.1 to 1.2 GB, and 23 instead of 398 MB | Skew, mixed partition specs |
| 4 | Predicate cache and automatic indexes | Starburst Warp Speed, Snowflake Optima, Redshift | Repeated filters on unsorted columns. Our own trial of a predicate cache (K3) gave 5% to 7% on repeated queries, one of them twice as fast | Size, entries never used again |
| 5 | One Bloom filter per partition when the build side is too big for one | Spark | Large joins on a shared bucket key, where a build side of over 4 million rows gets no Bloom filter today (J3) | Memory of all filters together |
| 6 | NDVs from the nearest ancestor snapshot | Trino | Statistics survive a commit. Measured: one appended row brings the estimate back to what it is without statistics | Stale counts. K2 found exact NDVs made neither TPC-H nor TPC-DS faster |
| 7 | Corrections from earlier runs | BigQuery | Repeated queries with bad estimates | A worse plan. Needs BigQuery's safeguards |
| 8 | Parallel decoding within one manifest | Ours, from measuring | 20,000 files in one manifest take about 45 ms with one worker or four, in 40 manifests 21 ms with four | None for answers |
| 9 | Any deterministic predicate on the dictionary before data pages are fetched | BigQuery | `LIKE` that matches nothing reads 31.5 KB where `=` reads 5.3 KB, plus a round trip saved | Predicates that can fail or are true for NULL |
| 10 | `LIMIT` and top-N start in row groups that match in full | Snowflake, Trino 32836 | Selective filters with `LIMIT` | Deletes |

**Set aside**

- **Manifest sampling and partition statistics for row counts** (Trino 30942, 31918). Trino plans statistics and splits separately. In iceblood the scan reuses what statistics decoded, so sampling only defers work. The exception is a table whose manifests a join filter later prunes.
- **Metadata cached for up to 7 days** (BigQuery) and **results reused by age** (Athena). Both can return stale answers. A snapshot ID costs one conditional request.
- **Distributed planning** (Iceberg on Spark). It is for clusters.

## Result reuse

| Engine | Key | Safeguards |
|---|---|---|
| [Dremio](https://www.dremio.com/blog/query-results-caching-on-iceberg-tables/) | Hash of the logical plan with views and UDFs expanded, Iceberg snapshot IDs and metadata paths, user | At most 20 MB as Arrow buffers. Written only after streaming completes. One writer among concurrent duplicates. A query whose result was too large isn't tried again for 24 hours |
| Snowflake | Query text, exactly | Same data, configuration and privileges. No non-deterministic functions. Kept 24 hours, extended by each use to 31 days at most |
| BigQuery | Query text | About 24 hours. Not for non-deterministic functions |
| [Athena](https://docs.aws.amazon.com/athena/latest/ug/reusing-query-results.html) | Query text and a maximum age, 60 minutes by default and 7 days at most | Doesn't check whether the source changed. `LIMIT` without `ORDER BY` isn't reused |

**How often it applies.** In the [Redshift fleet study](https://vldb.org/pvldb/vol17/p3694-saxena.pdf), about 80% of queries repeat in half of the clusters, the result cache answers about 20%, over half of the repeats come within 100 seconds, and 86.6% of tables see no inserts or deletes.

**For iceblood.** The best design is Dremio's, since views and formatting don't split the key:

- Key: normalized bound plan, snapshot ID and schema ID of every table, and every setting that changes answers, such as the time zone.
- Not cacheable: `now()`, `random()`, sequences, samples without a seed, reads inside a transaction with uncommitted changes, and plain files whose ETag isn't known.
- Values are Arrow buffers, in memory, within the cache's budget, and shared between the engines of one server.
- Different credentials never share an entry, as a catalog may filter by user.
- Benchmarks must run with the cache off.
- A second level pays more often than whole results: the hash tables of small build sides, keyed by scan, filters and snapshot.

## Incremental aggregates and materialized views

- **BigQuery** combines a materialized view with the base table's delta at query time, so a view that is behind still gives exact answers, and rewrites queries to use it.
- **Redshift** [refreshes incrementally by Iceberg snapshot](https://docs.aws.amazon.com/redshift/latest/dg/materialized-view-iceberg.html) for `SUM`, `COUNT`, inner joins and views without aggregation. `MIN`, `MAX`, `AVG`, `DISTINCT`, outer joins and windows take a full refresh.
- **Dremio** has two kinds of incremental refresh for Reflections: by snapshot, for tables that only grow (compaction doesn't break it), and by partition, which recomputes changed partitions. Nested grouping, windows and more than one changed source table take a full refresh. Autonomous Reflections consider 7 days of queries over 1 second, keep at most 100, create at most 10 a day, and disable an unused one for 7 days before dropping it.

**For iceblood.** Data files are immutable, so an aggregate state per data file never goes stale:

- State per file and grouping, kept as in row K10. A query merges the states of files wholly inside its filter and scans the rest.
- An append adds files without states, which are scanned. A compaction replaces states, which are then made again.
- A file with deletes loses its state. Subtracting deleted rows works for `SUM` and `COUNT` only.
- This handles `MIN`, `MAX` and `AVG`, which Redshift's delta can't, because states are merged and never subtracted.
- Exact `count(DISTINCT)` needs the value set per file, so it is worth it only for small sets.

## Partition-wise execution

Spark's storage-partitioned joins (`spark.sql.sources.v2.bucketing.*`, with Iceberg's `SparkPartitioningAwareScan`) use the table's partitioning in place of a shuffle. They cover aggregates and windows too.

| Case | Spark's rule |
|---|---|
| Both sides have the same transform of the join key | Joined partition by partition. On by default |
| A partition value on one side only | The other side gets an empty partition (`pushPartValues`). On by default |
| Skewed partitions | The smaller side is replicated to splits of the larger one (`partiallyClusteredDistribution`). Off by default |
| Bucket counts that differ but are compatible | `allowCompatibleTransforms`. Off by default, and not together with the skew option |
| Keys are a subset of the partition keys | Partitions are grouped. Off by default, as parallelism falls |
| Only one side is partitioned | The other is shuffled to match. Off by default |

The authors report [about an order of magnitude](https://vldb.org/pvldb/vol17/p4159-okolnychyi.pdf) for row-level writes on a cluster, where the gain is the shuffle. In one process the gain is memory and cache locality.

**Measured on iceblood**, 8 million rows in 16 identity partitions, 4 workers, local files:

| Query | Whole table | One partition |
|---|---:|---:|
| `GROUP BY b, u` with `count(DISTINCT x)`, 4 million groups | 1,065 to 1,193 MB, 1.35 s | 82 MB, 0.11 s |
| Join with 4 million rows on `(b, u)` | 398 MB, 0.88 s | 23 MB, 0.04 s |

With one partition per worker, the grouping should need about 330 MB. That is arithmetic, not a run.

**For iceblood**

- Applies when a grouping key or join key is an identity partition column or the source column of a `bucket` transform, and all files read have that partition spec.
- NULL is a partition of its own. It groups, and never joins.
- Partitions are packed into about as many units as workers, by row counts from manifests. A partition much larger than the rest goes through the usual path.
- No use when the result fits in cache anyway.
- The scan reads fewer files at once per partition, so read-ahead has to span the next partitions, or remote queries slow down.

## Statistics

- **NDVs after a commit.** Trino's `TableStatisticsReader.getLatestStatisticsFile` walks the parent chain and takes the nearest ancestor's statistics file. iceblood asks for the exact snapshot (`parse_distinct`). Expected groups for 1 million rows, where 500,000 is right: 1,000,000 with statistics, 156,660 after appending one row, 156,636 without any.
- **Statistics gathered while running.** [Redshift's JIT ANALYZE](https://aws.amazon.com/about-aws/whats-new/2025/11/amazon-redshift-jit-analyze-apache-iceberg-tables) samples files during a query, for queries that heuristics pick. Amazon claims up to 50 times on some TPC-DS queries, and closeness to precomputed statistics. How it chooses is closed. Snowflake samples NDVs when an Iceberg table is created or refreshed. For iceblood, a hash-table build already gives an exact NDV of its key, which could be kept by file set.
- **History.** [BigQuery's history-based optimizations](https://docs.cloud.google.com/bigquery/docs/history-based-optimizations) add semi-join reductions, swap join sides and adjust parallelism for a query seen before. A change is applied only with high confidence, measured afterwards, revoked if it didn't help, and never tried again for that query. Row K7 needs those rules.
- **No delete manifests for statistics** (Trino [27955](https://github.com/trinodb/trino/pull/27955)).
- **Sampling** (Trino [30942](https://github.com/trinodb/trino/pull/30942), open). Over 64 MB of manifests of a partitioned table, those inside the filter count by the manifest list, straddling ones are decoded first, and the rest is sampled by a hash of the path. The author gives over 20 s without it.
- **Partition statistics files** (Trino [31918](https://github.com/trinodb/trino/pull/31918), open): 813 to 21 ms for 500,000 files, by the author. Only for the exact snapshot, and deletes are subtracted only on v3 tables where all are vectors. iceblood writes these files and never reads them.

**Decoding measured on iceblood**, best of 5, 4 cores: 20,000 files in one manifest take 45 ms with 1 worker and 46 ms with 4. In 40 manifests, 46 ms and 21 ms. Avro blocks end in a sync marker, so one manifest can be split.

## Pruning

From Snowflake's [pruning paper](https://arxiv.org/abs/2504.11540), closed source, numbers theirs (99.4% of micro-partitions pruned over all workloads):

- **Order and cutoff.** Under `AND`, cheap and selective pruning checks run first, and a check that doesn't pay is stopped. Under `OR`, none may be dropped.
- **Fully matching partitions** are found by evaluating the inverted predicate. `LIMIT` reads those first.
- **Top-k** gets its first boundary from fully matching partitions, before any row is read.
- **Joins** send a value summary of the build side; partitions checked against it are pruned by 79% on average.

[Optima Metadata](https://www.snowflake.com/en/engineering-blog/snowflake-optima-metadata-query-pruning/) and Optima Indexing build statistics and hidden indexes from the observed workload. Starburst's Warp Speed builds an index per column and split on workers' NVMe, with Lucene for text, and doesn't serve functions such as `lower(x)`. Both are closed.

From Trino's source:

- `IN` sets over 200 values go to Iceberg as a span, plus the exact set per file. Files are rejected by path and partition before their statistics are decoded ([31947](https://github.com/trinodb/trino/pull/31947)). iceblood has no such limit.
- Ranges of consecutive values expand to bucket values, up to 4 times the buckets and at least 1,000 ([32197](https://github.com/trinodb/trino/pull/32197)). Built here, with up to 4,096 probes.
- `MIN`, `MAX` and `COUNT` from manifests only without deletes ([30441](https://github.com/trinodb/trino/pull/30441), closed). Spark also refuses `MIN` and `MAX` of strings whose bounds may be truncated.

## Runtime filters

| Technique | Source | Safeguards |
|---|---|---|
| Wait by expected benefit | Trino [32994](https://github.com/trinodb/trino/pull/32994), open, opt-in | No extra wait if under 100 MB would be sent to the join or under half the rows removed. Where a pipeline breaker is between, at most 10 s and a quarter of the work saved |
| Top-N bound as a filter on the scan, also through joins and aggregations | Trino [32250](https://github.com/trinodb/trino/pull/32250), [32663](https://github.com/trinodb/trino/pull/32663), open | Inclusive, so ties survive. Published every 50 ms at most. Not for floating point or values over 64 KB |
| One Bloom filter per partition of the build side | Spark [59866](https://github.com/apache/spark/pull/59866), [60752](https://github.com/apache/spark/pull/60752), [61217](https://github.com/apache/spark/pull/61217), off by default | Same transform on both sides. Built only if the build side is deterministic and can be read again. Filters start large and are folded to the target false-positive rate. A split without a filter for its partition isn't read |
| Bloom filter over the whole key tuple | Spark [60625](https://github.com/apache/spark/pull/60625), open | Beside those per key. We dropped this after measuring (J5) |
| Empty build side ends the join | Trino [32394](https://github.com/trinodb/trino/pull/32394) | Works here: with an empty build side, no data file of the other table is opened |

The joins research covers the first three in detail.

Iceberg's Spark reader filters only on partition source columns that are projected, and only files already planned. Ours also prunes manifests, row groups and pages.

## Execution on encoded data

[BigQuery's enhanced vectorization](https://cloud.google.com/blog/products/data-analytics/understanding-bigquery-enhanced-vectorization), closed source, numbers theirs:

- Filters and expressions run once per dictionary value. iceblood does that for text functions (`eval_cached`), after the pages are read.
- A predicate that is false for a file's whole dictionary skips the file. iceblood does this for value lists, not for `LIKE`, regular expressions or functions. On 2 million rows with 200 distinct texts, `=` without a match read 5,255 bytes and `LIKE` or `upper(x) =` 31,515 bytes.
- Groupings on dictionary columns with known cardinality index an array instead of hashing.
- [Short queries run in one stage](https://cloud.google.com/blog/products/data-analytics/short-query-optimizations-in-bigquery-advanced-runtime). iceblood has no stages.

Dictionary pruning is only safe if every page of the chunk is dictionary-encoded, the predicate can't fail, and it isn't true for NULL.

What production runs, from Snowflake's [workload study](https://www.vldb.org/pvldb/vol18/p5126-bress.pdf): scans and filters take 48.2% of CPU, joins 16.4% and aggregation 14.8%, and 46% of join keys are text.

## Parquet and metadata I/O

Trino at the commit below merges ranges up to 1 MB apart into reads of 8 MB at most, reads 48 KB for a footer, reads files under 3 MB whole, and fetches each merged range when it is first needed. Its recent changes, with our status:

| Change | iceblood |
|---|---|
| No page index for row groups that match in full ([32082](https://github.com/trinodb/trino/pull/32082)) | Not checked |
| Bloom filter header and bits in one read ([32081](https://github.com/trinodb/trino/pull/32081)) | Reads are merged (P8), this case not checked |
| Page index taken from the footer read if it is there ([32711](https://github.com/trinodb/trino/pull/32711), open) | Built (C1) |
| `LIMIT`-aware row group and page pruning ([32836](https://github.com/trinodb/trino/pull/32836), open) | Partly (K8) |
| Footer cache by path and size, off by default ([29684](https://github.com/trinodb/trino/pull/29684)) | Built for files of Iceberg tables (C1) |
| Manifest work of one large query starved a small one: median 0.9 to 10.2 s ([30975](https://github.com/trinodb/trino/pull/30975), closed) | Not checked. Concerns `serve` |

Iceberg's own open changes: a scan stops planning once its row limit is met ([18715](https://github.com/apache/iceberg/pull/18715)), a single 64 KB tail read ([18724](https://github.com/apache/iceberg/pull/18724)), and dictionaries read with a bounded range ([19557](https://github.com/apache/iceberg/pull/19557), 6.8 to 2.3 TiB in one uncontrolled comparison by the author).

## Correctness traps

| Trap | Source | iceblood |
|---|---|---|
| Java's `add_files` records bounds of `TIMESTAMP_MILLIS` columns in milliseconds, 1,000 times too small | Iceberg [19319](https://github.com/apache/iceberg/pull/19319), open | **Loses rows** on such a table, like any reader that trusts manifests: 0 rows instead of 784. Our `add_files` is right, and `repair_table` with `repair_column_metrics => true` corrects the table |
| File bounds merged although a row group has none | Iceberg [19537](https://github.com/apache/iceberg/pull/19537), open | Bounds of plain files are dropped then, by reading; `add_files` wasn't tried. Manifests from Java are trusted, as above |
| A range predicate treated as true for the NULL partition, so that `DELETE` removed those rows | Trino [32306](https://github.com/trinodb/trino/pull/32306), [32533](https://github.com/trinodb/trino/pull/32533) | Right, by running it |
| A strict bound on a `truncate` partition of text taken as fully enforced | Trino [32518](https://github.com/trinodb/trino/pull/32518) | Right, by running it for `SELECT` and `DELETE` |
| Partition values answered from files whose rows are all deleted | Trino [32590](https://github.com/trinodb/trino/pull/32590) | Not checked |
| INT96 bounds of parquet-mr before 1.8 | Trino [32944](https://github.com/trinodb/trino/pull/32944) | Doesn't arise in footers: `int_bound` takes none of INT96 |
| Join filters kept alive by a cache of compiled filters | Trino [31303](https://github.com/trinodb/trino/pull/31303) | Doesn't arise without such a cache. Applies to rows 4 and 5 of the ranking |

## What was checked

- **Read in source:** Trino `cd897675`, Iceberg `9b1c1326`, Spark `d2b0bd0f`. Pull requests by their descriptions, about 880 of the last year, and code only where this page names a class or function.
- **Closed source, from papers, documentation and posts only:** Snowflake, BigQuery, Redshift, Athena, Starburst Warp Speed, and Dremio's result cache and Reflections. Web pages were read through a summarizer.
- **Measured on iceblood** at `fee043c`, local files, 4 workers, one to three runs unless noted: [tests/lakehouse](../../tests/lakehouse/README.md). No remote runs, and no other engine was run.
- **By hand, not in a script:** the dictionary byte counts, the empty build side, and the `DELETE` cases.
- Speedups and shares are the authors' own.
