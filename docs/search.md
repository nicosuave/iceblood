# Search

Full-text search over text columns, with an optional index, and exact nearest-neighbour search over vectors.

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

A search reads the text of every row, unless the column has an index:

```sql
create index on tickets using text (body);                             -- `with (positions = false)` makes it smaller
reindex tickets;                                                       -- after new data came in
```

An index is optional and never changes an answer. It is a Puffin file beside the table's metadata, named in
its `statistics`, which other engines ignore. Data files that it doesn't cover are read as before. A text
that is only searched, and not shown, isn't read at all where the index can tell. `not` still reads the text.
On 4 million comments of Hacker News (586 MB compressed) an index took 18 seconds and 1.8 GB of memory to make
with 4 cores, and is 712 MB.

There is no ranking by relevance (BM25), no stemming and no `drop index` yet. New rows are found without
`reindex`, only more slowly. `--stats` shows `searched` and `answered` for a scan that used an index.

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
null vector has a null distance. `FLOAT[3]` is a list that must have 3 elements. Answers are always exact, by reading every
vector. There is no vector index yet.
