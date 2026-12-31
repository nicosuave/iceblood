# Checks of full-text search

They need `pip install duckdb "pyiceberg[sql-sqlite,pyarrow]" pyiceberg-core snowballstemmer`. `BIN` is the built `iceblood`. All
files go in `fts` and `hn` in the temporary directory.

- `mk.py [ROWS_PER_FILE]` makes a table of eight files, with common and rare words, nulls, and position and
  equality deletes. `cmp.py BIN SEED N [scan|index|words]` then compares N random filters of words, phrases, prefixes and words with errors with `ref.py`, a second
  writing of the word rules: by scanning, with an index, or with an index without positions.
- `rank.py BIN SEED N [scan|index|fresh|holes]` compares the scores and the order of N random `bm25` searches over that table with the
  formula in Python. `fresh` is a table without deletes, whose totals the index knows; `holes` is one with position deletes alone.
  With an index it also fails if fewer than half of the searches take their totals from it.
- `same.py BIN LAKE TABLE ID TEXT N [SEED]` compares N random rankings of rare and common words over a larger table with the index and without.
- `grow.py BIN SEED N [OLD]` changes a table N times at random (rows added, deleted, updated, compacted, `REINDEX`) and compares searches
  and rankings with the index and without after each change.
- `compact.py BIN SEED N` compacts N random tables, in order or sorted, whole or in part, with files that no index covers and deleted rows,
  and compares searches and rankings with the index and without.
- `fields.py BIN SEED N` compares N random `bm25f` rankings over one to three columns with the formula written again in Python: without indexes, with indexes on some and on all columns, and after inserts and deletes.
- `like.py BIN SEED N` compares N random `LIKE`, `ILIKE`, `contains` and `regexp_matches` filters, cut from the texts of the table, with and without a text index.
- `fuse.py BIN SEED N` fuses N random text and vector rankings by `fuse(..)` and computes the same itself from the two queries' rows.
- `stems.py BIN SEED [TEXTFILE]` compares every stemmer with the original (`pip install snowballstemmer`), on the words of a file
  and 200,000 made of the stemmer's own endings.
- `hn.py ROWS FILES` makes a table of public Hacker News comments, read from ClickHouse's S3 bucket. `time.py BIN
  [index]` times six searches over it. Our numbers are from `hn.py 4000000 8`.
- `pyiceberg_opens.py BIN` has PyIceberg open, read and add to a table with a text and a vector index, also one whose metadata an earlier build wrote.
- `keys.py BIN LAKE TABLE N [URL]` adds an equality delete of N ids to a table, for timing. `inserts.py BIN PARQUET N` times searches after each of N
  small `INSERT`s.
- `s3.py` copies that table to a bucket, and `s3time.py BIN S3SIM` times the same searches, and rankings, over simulated S3 with
  and without an index, each from nothing, with the bytes and requests that the store counted.
- `engines.py ENGINE [BIN]` runs the same searches and rankings in iceblood, ClickHouse, DuckDB or Tantivy on a local disk.
  It needs `pip install chdb duckdb==2.0.0 duckdb-extension-fts==2.0.0 tantivy pyarrow`.
- `measure_bounds.py PARQUET [COLUMN]` simulates what a ranking has to read: how many blocks reach the bar by our bounds and by
  their true best, and the bytes of lists that may be read only at candidates. For [the second review](../../docs/research/search-second-review.md),
  40 seconds over the comments of `hn.py` in one file; needs numpy and pyarrow.
- `searchbench_make.py DIR [GROUPS] [first|spread]` gets a sample of the logs of [SearchBench](https://github.com/quickwit-oss/searchbench),
  448 MB and 9.9 million rows by default. `searchbench.py load BIN LAKE SOURCE` makes the table and its index, `check BIN LAKE SOURCE` compares
  the answers of its 92 queries with DuckDB and with BM25 written again, and tells which of them the index serves,
  `answers BIN LAKE LOG.gz` compares them with a published run where DuckDB would need too much memory, and
  `run OUT.json LAKE NAME=BIN..` times them cold and hot for several builds: on a local disk, with `S3SIM` on simulated S3, or on S3.
  The queries are in `searchbench.sql`, with those that we can't express or rank otherwise.
- `lucene.py TABLE OUT NAME=BIN..` compares rankings in Lucene and in builds of iceblood over a table such as that of `hn.py`: warm, with one
  segment and several, one thread and several, top 10 and 100, and explains where the best rows differ. It runs in the image of `lucene/Dockerfile`,
  which has pinned versions of Java and Lucene:
  `docker build --build-arg BASE=<an image that runs iceblood, with Python, pyarrow and numpy> -t iceblood-lucene tests/fts/lucene`.
