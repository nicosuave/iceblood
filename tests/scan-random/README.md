# Random filters over types that are easy to get wrong

Each script writes tables with PyIceberg whose files, pages and partitions are laid out to invite wrong skipping, asks random queries
and compares the answers with DuckDB's over the same rows. Needs `pip install -r ../requirements.txt`. Tables are made in
`$ICEBLOOD_TESTS`, or `iceblood-tests` in the temporary directory. `BIN` is an iceblood binary, `N` the number of queries, and `SEED`
makes a run repeatable. A script ends with an error when an answer differs.

- `byt.py BIN N SEED`: strings, binaries, UUIDs and times, with statistics that writers cut short.
- `uuid_prune.py BIN`: UUID predicates against `VARCHAR` literals, with the most rows each may read, so that page pruning is covered.
- `bytpart.py BIN`: tables partitioned by those types, with every transform they allow.
- `few_groups.py BIN [SEED [N]]`: plain files whose filters leave few large row groups, which workers cut by pages, with other columns, widths, codecs and encodings in each, and files
  with thousands of row groups, whose footers are decoded in parts. Several statements in one process, against DuckDB.
- `dec.py BIN N SEED`: decimals up to 38 digits, around the edges of 64 bits.
- `decpart.py BIN`: tables partitioned by such decimals.
- `eqbyt.py BIN`: equality deletes on UUIDs, binaries and times. Reads through the simulated store: build it with
  `blood build s3sim_app.main --release -o s3sim` and name it in `$S3SIM`.
- `eqtext.py BIN [SEED [N]]`: equality deletes on text and integers with dictionaries, together with filters on the same columns. Uses the
  simulated store, as `eqbyt.py` does.
- `text_lists.py BIN SEED N`: `=` and `IN` on text columns of Parquet files that differ in dictionary size, nulls, page size and
  dictionary fallback, beside other filters.
- `holding.py BIN [SEED [N]]`: `LIKE`, `ILIKE` and `contains`, with escapes and wildcards, beside other filters, over plain, dictionary and delta encoded strings,
  with and without `text-search`.
- `pairs.py BIN SEED N`: filters that compare two columns, beside filters on one column, over plain Parquet with and without nulls,
  dictionaries and data page v2.
- `extremes.py BIN SEED N`: `min`, `max`, `arg_max` and the like, and `ORDER BY` with `LIMIT`, with filters over a table of several files, before and after a delete.
- `no_nulls.py BIN SEED N`: filters that ask about nulls, over columns that have none, some, or none in some files.
- `proven_texts.py BIN SEED N`: filters on text at and around the bounds of files, which prove some of them for every row.
- `plainly.py BIN SEED N`: filters said in a roundabout way (`CASE`, `abs`, `greatest`, rounding, casts to text, lists of days, rows of columns), and that they open only the files they need.
- `dictionaries.py BIN SEED N`: filters on 15 types of numbers, dates and times in dictionaries, which may lack every value asked for, in long runs or not, in one large row group or many.
- `weak.py BIN SEED N`: filters that pass most rows beside the keys of a join, with columns read at once, after the filters and as the engine likes. Reads through
  the simulated store, as `eqbyt.py` does.
- `nest.py BIN N`: fields of structs, with nulls at each level.
- `tz.py BIN N SEED`: timestamps with and without a zone, and partitions by year, month, day and hour.
- `sess.py BIN N SEED [CACHE_MB [TABLES]]`: many queries on one server, so that later ones are answered from its caches. TPC-H at scale
  factor 1, made on first use, read through the simulated store.
