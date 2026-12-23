# Search

Full-text search over text columns, with an optional index, and nearest-neighbour search over vectors,
exact or through an index.

## A small example

```sql
create table notes (id bigint, body varchar, embedding float[3]);
insert into notes values
  (1, 'disk failure on node-7',      [0.9, 0.1, 0.0]),
  (2, 'new ssd installed in node-3', [0.1, 0.9, 0.1]),
  (3, 'network failure, disk fine',  [0.5, 0.2, 0.8]);

create index on notes using text (body);

select id from notes where hasAllTokens(body, 'disk failure');      -- 1 and 3
select id from notes where hasPhrase(body, 'disk failure');         -- 1
select id, bm25(body, 'disk failure') score from notes order by score desc, id;
select id from notes order by embedding <=> [1, 0, 0] limit 2;      -- 1 then 3
select id from notes where hasAnyTokens(body, 'disk ssd')
order by embedding <-> [0, 1, 0] limit 1;                           -- 2: a text filter, ranked by vector
```

Run one statement at a time.

## Text

```sql
select id, body from tickets where hasAllTokens(body, 'disk failure');  -- both words, anywhere
select id, body from tickets where hasAnyTokens(body, 'disk ssd nvme'); -- one of them
select id, body from tickets where hasPhrase(body, 'disk failure');     -- one right after the other
select count(*) from tickets where not hasToken(body, 'disk');          -- takes a single word
```

A word is a run of letters and digits, whatever their case. Everything else parts words, so
`node-7` is two. Chinese characters and hiragana count as a word each. The words to look for must be
constant. A null text is neither found nor not found.

`bm25` ranks. It takes a text column of a table in the same `from`, not of a view or a subquery, and the words to
look for, and gives more to texts that have them often, are short, or have the rarer ones:

```sql
select id, bm25(body, 'disk failure') as score from tickets where hasAnyTokens(body, 'disk failure')
order by score desc, id limit 10
```

The formula is Lucene's, with k1 = 1.2 and b = 0.75. How rare a word is, and how long texts are on average, is
taken from the whole table, whatever else the query asks for. A text without the words has 0, a null has null.
Without an index it reads every text of the table for that. With one it reads the index, and the texts only of files
that the index doesn't cover. Deleted rows count for nothing, in the statistics either.

A search or a ranking reads the text of every row, unless the column has an index:

```sql
create index on tickets using text (body);                             -- `with (positions = false)` makes it smaller
reindex tickets;                                                       -- after new data came in
```

An index is optional and never changes an answer. It is a Puffin file beside the table's metadata, named in
its `statistics`, which other engines ignore. Data files that it doesn't cover are read as before. A text
that is only searched, and not shown, isn't read at all where the index can tell. `not` still reads the text.
On 4 million comments of Hacker News (586 MB compressed) an index took 12 seconds and 1.5 GB of memory to make
with 4 cores, and is 521 MB, of which positions are 280.

There is no stemming and no `drop index` yet. New rows are found without
`reindex`, only more slowly. After compaction, run `reindex` too. It joins small parts
of an index as it adds new data, so an index that grows bit by bit stays in few pieces. Iceberg keeps one statistics file
for each snapshot, so Spark's `compute_table_stats` on the snapshot that has an index drops the index, and so does its
`expire_snapshots` when that snapshot goes. Searches still give the same answers. How each index was made stays in a table
property (`iceblood.index.text.` and the column's id), and `reindex` makes it again from that, vector indexes too.
`--stats` shows `searched` and `answered` for a scan that used an index.

## Vectors

Vectors are columns of `list<float>` or `list<double>`. The nearest ones are found by sorting:

```sql
SELECT id, title FROM docs ORDER BY embedding <=> [0.12, -0.5, 0.33] LIMIT 10
```

| Function | Operator | |
|---|---|---|
| `array_distance` | `<->` | straight-line distance |
| `array_cosine_distance` | `<=>` | 1 less the cosine of the angle |
| `array_cosine_similarity` | | the cosine |
| `array_inner_product`, `array_dot_product` | | |
| `array_negative_inner_product`, `array_negative_dot_product` | | least for the best match, so it can be sorted by |

All of them also exist as `list_…`. They follow DuckDB: both vectors must have the same length and no nulls in them, and a
null vector has a null distance. `FLOAT[3]` is a list that must have 3 elements. Their answers are always exact, by reading
every vector.

An index finds the nearest rows without that, and may miss some of them. It is used only where a query allows it, by `approx_`
in front of a function's name, and only for `ORDER BY` one such distance from a constant, nearest first, with a `LIMIT`:

```sql
CREATE INDEX ON docs USING ivf (embedding) WITH (metric = 'cosine');          -- or l2, which is the default, or ip
SELECT id, title FROM docs ORDER BY approx_array_cosine_distance(embedding, [0.12, -0.5, 0.33]) LIMIT 10;
SELECT id, title FROM docs ORDER BY approx_array_cosine_distance(embedding, [0.12, -0.5, 0.33], 64) LIMIT 10;
REINDEX docs;                                                                 -- after new data came in
```

The third argument is how many of the index's lists are looked at, 32 without it: more find more and take longer. The rows
found are ranked by their exact distances, which are also what the function gives. Rows of data files that the index doesn't
cover are all looked at, and deleted rows never show up. With a `WHERE`, the rows that pass are found first and the index
chooses among those, looking at more lists the fewer they are. The answer is exact without an index for the metric, with a
filter on the vectors or their distance, and above a join.

`WITH (lists = 1000)` sets how many clusters there are; otherwise there are twice the square root of the rows, or one for 200
rows if that is fewer. An index keeps a copy of the vectors, so that a search reads the few hundred it needs and not the pages
of the table that they are in. For 768 floats that is 3.3 KB a row; `WITH (vectors = false)`
leaves them out, which makes it 0.2 KB. Columns of doubles are never copied. All of it is in Puffin files beside the table's
metadata. Making an index holds up to half of the memory limit; a large table gets several files.

`REINDEX` indexes the data files that are new, and does nothing when there are none. It joins them with the parts of the
index that have at most twice as many rows, so an index that grows bit by bit keeps few parts. When that takes in every
part, the index gets new clusters, as many as suit the rows by then. Parts mostly of data files that are gone are made
again without those. The old Puffin files stay for older snapshots until these expire.
