# Full-text and vector search

iceblood supports full-text search with BM25 ranking (optionally accelerated by inverted indexes) and exact or IVF-indexed approximate nearest-neighbor vector search. Both can be combined in hybrid queries.

## Quick example

```sql
CREATE TABLE notes (id BIGINT, body VARCHAR, embedding FLOAT[3]);
INSERT INTO notes VALUES
  (1, 'disk failure on node-7',      [0.9, 0.1, 0.0]),
  (2, 'new ssd installed in node-3', [0.1, 0.9, 0.1]),
  (3, 'network failure, disk fine',  [0.5, 0.2, 0.8]);

CREATE INDEX ON notes USING text (body);

SELECT id FROM notes WHERE hasAllTokens(body, 'disk failure');            -- 1, 3
SELECT id FROM notes WHERE hasPhrase(body, 'disk failure');               -- 1
SELECT id, bm25(body, 'disk failure') AS score FROM notes ORDER BY score DESC, id;
SELECT id FROM notes ORDER BY embedding <=> [1, 0, 0] LIMIT 2;            -- 1, 3
SELECT id FROM notes WHERE hasAnyTokens(body, 'disk ssd')
  ORDER BY embedding <-> [0, 1, 0] LIMIT 1;                               -- 2 (hybrid search)
```

## Full-text search

### Predicates and tokenization

```sql
SELECT id, body FROM tickets WHERE hasAllTokens(body, 'disk failure');    -- all tokens anywhere
SELECT id, body FROM tickets WHERE hasAnyTokens(body, 'disk ssd nvme');   -- any token
SELECT id, body FROM tickets WHERE hasPhrase(body, 'disk failure');       -- adjacent tokens in order
SELECT count(*) FROM tickets WHERE NOT hasToken(body, 'disk');            -- single token
SELECT id, body FROM tickets WHERE hasTokenPrefix(body, 'fail');          -- failure, failed, failing
SELECT id, body FROM tickets WHERE hasTokenFuzzy(body, 'falure');         -- failure: up to 2 edits
```

- **Tokenization**: Case-insensitive alphanumeric runs separated by any non-alphanumeric character (`node-7` tokenizes as `node` and `7`). Han (CJK) characters and hiragana are each emitted as individual tokens.
- **Edit distance**: `hasTokenFuzzy(column, token[, distance])` counts insertions, deletions, substitutions, and transpositions of adjacent characters (optimal string alignment). `distance` is 0, 1, or 2; the default is 0 for tokens under 3 characters, 1 under 6, and 2 otherwise.
- **Prefix and fuzzy terms**: Both functions take a single token, have no stemmer argument, and can be combined with `bm25`, which itself matches exact tokens or stems only. A text index resolves them from its dictionary: on 4 million comments, 2 ms for a prefix and 24 to 50 ms for a fuzzy term, against 2.6 to 10 s by scanning.
- **`LIKE` and regular expressions**: `LIKE`, `ILIKE`, `contains`, `starts_with`, `ends_with`, and `regexp_matches` on a column, or on `lower(column)`, use a text index without a stemmer, too. See [Substring and pattern filters](#substring-and-pattern-filters).
- **Constraints**: Query strings must be compile-time constants. `NULL` strings evaluate to `NULL` (neither matching nor non-matching).

### Substring and pattern filters

```sql
SELECT id FROM tickets WHERE body LIKE '%garbage collector%';             -- *garbage AND collector*
SELECT id FROM tickets WHERE body ILIKE '%nvme%' OR body ILIKE '%ssd0%';  -- *nvme* OR *ssd0*
SELECT id FROM tickets WHERE regexp_matches(body, 'dis[ck] (failure|error)');
```

- **Candidate rows**: Every match contains the literals of the pattern. The index resolves their tokens to candidate rows, and the filter then runs on the text of those only, so results are the same as without an index.
- **Token fragments**: A literal may begin or end inside a token. A prefix reads one range of the dictionary; a suffix or infix reads the entire dictionary, and is only looked up from 4 characters on and if the literal has no complete token or prefix of 5 characters.
- **Not indexed**: Patterns without such a literal (`'%a_b%'`, `'[0-9]+'`), a non-constant pattern, `NOT LIKE`, non-ASCII literals under `ILIKE` or `lower()`, an `OR` with a side that isn't indexed, and dictionaries that are large compared with the files left to read. These scan.

### Stemming

An optional third argument compares word stems instead of exact tokens, in every predicate and in `bm25`:

```sql
SELECT id FROM tickets WHERE hasAllTokens(body, 'disk failure', 'english');       -- also finds "disks failures"
SELECT id, bm25(body, 'failing disks', 'english') AS score FROM tickets ORDER BY score DESC, id LIMIT 10;
SELECT stem('failures', 'english');                                               -- failur
CREATE INDEX ON tickets USING text (body) WITH (stemmer = 'english');             -- tickets_body_english_idx
```

- **Stemmers**: `english` (also known as Porter2), `german`, `french`, `spanish`, `italian`, `portuguese`, `swedish`, `norwegian`, `danish`, and `russian`, all from Snowball 3.2. No stop words are removed.
- **Matching index**: The query selects the stemmer, never the index. A text index stores either exact tokens or the stems of one stemmer, records which, and only serves queries that ask for the same. Other queries scan. A column can have one index of each kind.

### BM25 ranking

`bm25(column, query)` scores rows using Lucene's BM25 formula ($k_1 = 1.2$, $b = 0.75$):

```sql
SELECT id, bm25(body, 'disk failure') AS score
FROM tickets
WHERE hasAnyTokens(body, 'disk failure')
ORDER BY score DESC, id
LIMIT 10;
```

- `column` must be a text column of a base table. Views, subqueries, CTEs, joins, and `UNION`s of one table may pass it on or rename it, but not compute it (`bm25(upper(body), ...)` is an error).
- Corpus statistics (document frequency and average document length) are computed over the entire table regardless of other filters.
- Non-matching rows score `0`; `NULL` values return `NULL`.
- Without an index, `bm25` scans the full text column. With a text index, it reads only the index plus any data files not yet covered by the index.
- **Top-k pruning**: `ORDER BY score DESC LIMIT k` runs block-max MAXSCORE on a text index, then materializes only the selected rows. The score may also be a sum of `bm25` over several indexed columns, each times a constant above 0. Data files not yet covered are scored by reading them. All kinds of deletes are supported; equality deletes add a scan of their key columns.
  - **Filters**: `hasToken`, `hasAllTokens` and `hasAnyTokens` on the ranked columns, also with `AND`, `OR` and `NOT`, are part of the search in the index. Other filters either run first, so that the index ranks only the rows they leave, or drop rows from a larger choice, whichever should read less. Filters on a text go first only if an index finds their rows, as for `hasPhrase` and most `LIKE` patterns.
  - **What scores every matching row instead**: rankings of joined or grouped rows, `LIMIT` plus `OFFSET` above 10,000, scores with a negative or variable factor or with other terms, filters on the ranked text that no index answers (such as most regular expressions), and texts that repeat so often that more than 1 in 40 rows score as well as the last one wanted, where `ORDER BY` has more keys or the score has several words.
  - **Too few matches**: If fewer rows than the limit have one of the words, rows that score 0 fill it up, which takes a scan. `WHERE hasAnyTokens(body, 'disk failure')` spares that; `WHERE score > 0` doesn't.
  - **What is read**: The lists of rows and counts of each word are read whole from every index part that has the word. Pruning saves computation, not requests. Lists that were read stay in memory, checked and ready, for later queries of the same process, with the lengths of texts and what is worked out from both for words that come up again. All of that takes up to a quarter of `--cache-memory`.

### Ranking over several columns

`bm25f([columns], query [, [weights]] [, stemmer])` ranks rows by several text columns of one table as a single weighted document (BM25F):

```sql
SELECT id, bm25f([title, body], 'disk failure') AS score FROM tickets ORDER BY score DESC, id LIMIT 10;
SELECT id, bm25f([title, body], 'disk failure', [3, 1], 'english') AS score FROM tickets ORDER BY score DESC, id LIMIT 10;
```

- **Weights**: One constant per column, above 0; the default is 1 each. A weight multiplies the term frequencies and the length of its column.
- **Statistics**: As in Lucene's `CombinedFieldQuery`, term frequencies and lengths are weighted sums over the columns. The document frequency of a term and the number of documents are those of the column with the highest value.
- **Compared with a sum**: `3 * bm25(title, q) + bm25(body, q)` is pruned too, but saturates each column separately, so one term in both columns can outweigh two different terms, and a term that is common in `body` counts as rare in `title`.
- **NULL**: A `NULL` column counts as empty; the score is `NULL` if all columns are.
- **Indexes**: If each column has a text index with the same stemmer, `ORDER BY score DESC LIMIT k` reads the indexes and the selected rows only. Block-max pruning bounds a term's score over all columns together, more loosely than `bm25` does for one: on 2 million rows and 4 cores, 57 to 63 ms for a rare term and 114 ms for `the quick`, against 38 ms with `bm25`.

### Inverted text indexes

```sql
CREATE INDEX ON tickets USING text (body);                          -- WITH (positions = false) omits phrase positions
REINDEX tickets;                                                    -- cover all data files now
DROP INDEX tickets_body_idx ON tickets;                             -- the default name is <table>_<column>_idx
```

- **Exact & optional**: Text indexes never change query results. They are stored as Iceberg Puffin files referenced in table `statistics` (safely ignored by other engines).
- **Incremental coverage**: Data files added after indexing are scanned normally and combined with index results. New rows are always found even before running `REINDEX`, which also [merges index parts](#merging-index-parts), whether or not there are new files, and rewrites parts created by an older version that lack the current format's features. Until then such parts are still used.
- **Automatic updates**: iceblood's own writes update text and IVF indexes after their commit. Compaction (`rewrite_data_files`) indexes every file it writes. Text indexes are merged by renumbering rows, without reading the text of rows that are already indexed: on 4 million comments this adds 5 seconds to a compaction of 5.5. IVF indexes keep their codes and vectors in the same way, unless the table has grown or shrunk enough for new clusters. `INSERT`, `UPDATE`, `MERGE`, `COPY`, and `add_files` index new files once 16 of them, or 8 MiB of the indexed column, are uncovered. Rows added inside a transaction are covered by the first update after it. A failed update never fails the statement; its files are scanned until the next update, and the span `update indexes` in the statement's [profile](performance.md#statement-profiles---profile-and---profile-output) or [trace](tracing.md) has the error. Set the table property `iceblood.index.follow = 'false'` to turn this off. Files written by other engines are covered by the next update or `REINDEX`.
- **Snapshots in catalogs**: An Iceberg catalog checks no commit requirement about `statistics`. So in a REST or SQL catalog each commit that changes an index (`CREATE INDEX`, `REINDEX`, `DROP INDEX`, an automatic update, or an expiry that moves index files) also adds a `replace` snapshot without file changes. Of two such commits at once the second then gets a conflict and is worked out again, instead of undoing the first.
- **Late column reads**: If a text column is only filtered/scored and not projected, the underlying Parquet text column is skipped for indexed files (`NOT hasToken(...)` still reads the text column).
- **Build cost example**: Indexing 4 million Hacker News comments (586 MB compressed) took 12 seconds and 1.5 GB RAM on 4 cores, producing a 493 MB Puffin index (241 MB for token positions, which `positions = false` leaves out).
- **Spark interop**: Because Iceberg keeps one statistics file per snapshot, running Spark's `compute_table_stats` on the snapshot holding a text index (or Spark's `expire_snapshots` when that snapshot expires) drops the index. Queries continue returning exact results. The definition of each index, text or IVF, is also kept in a table property (`iceblood.index.<kind>.<column id>`), and `REINDEX` rebuilds a dropped index from it.
- **PyIceberg interop**: PyIceberg up to 0.12.0 rejects table metadata that contains unrecognized `statistics` blob types. iceblood therefore lists the contents of an index file in a table property (`iceblood.blobs.<file name>`) instead of in the file's `statistics` entry, and PyIceberg can read and append to tables with text and IVF indexes. For a table indexed by an earlier build, `REINDEX t` converts the metadata.
- **Prefix searches on older parts**: Index parts created before `hasTokenPrefix` existed don't cover it; their files are scanned until `REINDEX`.
- **Diagnostics & limitations**: `--stats` reports `searched` and `answered` counters for index-assisted scans. `DROP INDEX` leaves the Puffin files to [`remove_orphan_files`](maintenance.md#removing-orphan-files).

## Vector search

### Exact nearest-neighbor search

Vector columns use `FLOAT[]` (`LIST<FLOAT>`), `DOUBLE[]` (`LIST<DOUBLE>`), or fixed-length `FLOAT[N]`.

```sql
SELECT id, title FROM docs ORDER BY embedding <=> [0.12, -0.5, 0.33] LIMIT 10;
```

| Function | Operator | Metric |
|---|---|---|
| `array_distance` | `<->` | Euclidean (L2) distance |
| `array_cosine_distance` | `<=>` | Cosine distance (`1 - cosine_similarity`) |
| `array_cosine_similarity` | | Cosine similarity |
| `array_inner_product`, `array_dot_product` | | Inner (dot) product |
| `array_negative_inner_product`, `array_negative_dot_product` | | Negative inner product (smaller = closer, for ascending `ORDER BY`) |

All functions also have `list_*` aliases and match DuckDB semantics: vectors must have equal lengths with no `NULL` elements, and a `NULL` vector produces a `NULL` distance. Exact functions always scan every vector.

### Approximate nearest-neighbor search (IVF index)

Build an IVF index to avoid full vector scans, and opt in to approximate search with the `approx_` function prefix in an `ORDER BY ... LIMIT` query against a constant vector (ascending for distance metrics, descending for `approx_array_cosine_similarity`, `approx_array_inner_product`, and `approx_array_dot_product`):

```sql
CREATE INDEX ON docs USING ivf (embedding) WITH (metric = 'cosine');        -- metric: 'l2' (default), 'cosine', or 'ip'
SELECT id, title FROM docs ORDER BY approx_array_cosine_distance(embedding, [0.12, -0.5, 0.33]) LIMIT 10;
SELECT id, title FROM docs ORDER BY approx_array_cosine_distance(embedding, [0.12, -0.5, 0.33], 64) LIMIT 10;
REINDEX docs;                                                               -- cover all data files now
DROP INDEX docs_embedding_idx ON docs;                                      -- drops all indexes of that name, whatever their metric
```

- **Probe count (`nprobe`)**: The optional third argument sets how many IVF clusters to probe. Higher values improve recall at higher latency. By default the query vector decides: iceblood probes every cluster whose centroid is at most 1.12 times as far as the nearest one, at least 24 and at most 64 (always 32 for `metric = 'ip'`).
- **Exact re-ranking**: Candidate rows retrieved from the index are scored and ordered by their exact distances. The quantizer's error bound sets their number per query: from $\max(30, 2k)$ to $\max(4000, 10k)$ for the top $k$, followed by a second exact-distance round over any remaining candidates whose lower bound could still beat the $k$-th exact distance.
- **Freshness & deletes**: Unindexed data files are scanned exhaustively and merged with index candidates; deleted rows are excluded. Position deletes and deletion vectors are applied inside the index search, and more clusters are probed the more rows are deleted, so recall holds without a `REINDEX`. Rows removed by equality deletes still take up candidate slots.
- **Filtered search**: With a `WHERE` clause, iceblood evaluates the filter first and adaptively probes more clusters when selectivity is high or when matching rows are concentrated in clusters far from the query vector.
- **Automatic exact fallback**: Queries fall back to an exact scan if no index matches the requested metric, if there is a predicate on the vector or distance other than `embedding IS NOT NULL`, or if the `ORDER BY` is above a join.
- **Index options & storage**:
  - `WITH (lists = N)` sets the number of IVF clusters (default: $\min(2\sqrt{\text{rows}}, \text{rows} / 200)$).
  - By default, the index embeds quantized/raw copies of `FLOAT` vectors so queries fetch only candidate vectors rather than full Parquet pages (~3.3 KB/row for 768-dim floats). Set `WITH (vectors = false)` to omit vector copies (~0.2 KB/row). `DOUBLE` vectors are never copied into the index.
  - Stored as Puffin files alongside table metadata. A build gathers up to 50% of `--memory`; a larger part is sorted by cluster in temporary files under `--temp`, which take as much space as the index. Parts are split at about 32 GB.
- **Incremental `REINDEX`**: Indexes newly added data files and [merges parts](#merging-index-parts). New rows go into the existing clusters. When a merge spans all parts and the number of clusters that suits the table (or `lists`) differs from the current one by more than half, new clusters are found from all rows; otherwise codes and vectors are copied. Replaced Puffin files remain intact for historical snapshots until those snapshots expire.

## Merging index parts

Each query consults every part of an index, so `REINDEX` bounds their number, for text and IVF indexes alike:

- **What is merged**: The largest part with at most twice the rows of all smaller parts and the new files together is merged with all of these. Parts with mostly rows of removed data files are merged whatever their size. Afterwards each part has more than twice the rows of all smaller ones together, so the number of parts grows with the logarithm of the table's rows until parts reach the largest size, and from there on with its size.
- **Write amplification**: A row that is written again lands in a part at least 1.5 times as large as its last, so it is rewritten a logarithmic number of times as the table grows. `REINDEX` on a large table with one small part or a few new rows writes only a small part and leaves the large one alone: rewriting gigabytes would save each query one small part.
- **No-op**: Without new files, parts are merged only if fewer are left. Otherwise `REINDEX` writes nothing and makes no snapshot, however often it runs.
- **Largest parts**: Parts of at least half the largest size stay as they are. That is 128 MiB of compressed text, or 1/16 of `--memory` if less, for a text index, and about 32 GB of vectors for an IVF index.
- **Memory of a text index**: The table gets all parts of a text index in one step. Finished parts wait in memory up to 1/8 of `--memory`, and then in a temporary file under `--temp`, which takes up to as much space as the index.
- **After inserts**: The automatic update after an `INSERT` merges the same way, but never rewrites an IVF part of more than 100,000 rows, so that the statement doesn't wait for it. A table that grows by large inserts gathers IVF parts until the next `REINDEX` or compaction.

## Hybrid search

`fuse` in `FROM` combines two rankings, such as a text and a vector search, into one:

```sql
SELECT d.id, d.title, f.score
FROM fuse(
  (SELECT id, bm25(body, 'disk failure') AS s FROM docs ORDER BY s DESC LIMIT 100),
  (SELECT id, approx_array_cosine_distance(embedding, [0.12, -0.5, 0.33]) AS dist FROM docs ORDER BY dist LIMIT 100)
) f JOIN docs d USING (id)
ORDER BY f.score DESC LIMIT 10;
```

- **Inputs**: Two subqueries with the same number of columns: one or more key columns, then the score. Each has to be ordered by its score. `DESC` means that the highest value is the best. The subqueries use their indexes as they would alone, and `LIMIT` sets the number of candidates.
- **Output**: One row per key, with the columns of the key, `score` (highest is best), `first_score`, and `second_score` (the input values, `NULL` if the key is only in the other input). The rows have no order.
- **Edge cases**: A key that is in one input only gets that input's part. `NULL` and `NaN` scores add nothing. If all scores of an input are equal, each counts as 0.5 with `minmax`.

| Option | Default | Description |
|---|---|---|
| `method` | `'minmax'` | `'minmax'` scales each input's scores to 0..1 and adds them weighted. `'rrf'` is reciprocal rank fusion: the sum of `1 / (k + rank)`, where equal scores share a rank. |
| `weight` | `0.7` | `minmax` only: the weight of the second input, from 0 to 1. The first gets the rest. |
| `k` | `60` | `rrf` only. |

The default weight suits a vector search as the second input; [the research notes](research/search-second-review.md) name the study it is from.

## Index introspection

`SHOW INDEXES FROM <table>` returns one row per text or IVF index:

| Column | Description |
|---|---|
| `index_name`, `column_name` | Name of the index and of the indexed column |
| `method`, `options` | `text` or `ivf`, and the options it was built with |
| `parts`, `bytes` | Number of index parts and their total size |
| `files`, `files_indexed` | Data files in the table, and how many of them the index covers |
| `rows`, `rows_indexed` | The same in rows, including deleted rows that are still stored |

If `files_indexed` is lower than `files`, the remaining files are scanned at query time until the next automatic update or `REINDEX`. An index with 0 parts was dropped by another engine, or its files are gone; `REINDEX` rebuilds it.
