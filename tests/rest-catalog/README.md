# REST catalogs

`restcat.py` is a strict Iceberg REST catalog, together with a store that checks every signature and takes a table's keys only for that
table. It knows the ways real catalogs differ: the credentials they take (OAuth, a token, AWS signatures), how answers are sent (chunked,
gzip, one a connection), where a table's keys stand, prefixes with odd letters, and keys and tokens that run out in the middle of a query.
Its top lists the modes. All keys are made up.

```sh
pip install -r ../requirements.txt
python run.py /path/to/iceblood                          # 16 modes, about a minute
python run.py /path/to/iceblood oauth+vended 8 0 4       # one mode, with keys that last 8 seconds and reads that take 4
```

`run.py` makes TPC-H at scale factor 0.1 on first use, in `$ICEBLOOD_TESTS` or `iceblood-tests` in the temporary directory. It
compares with DuckDB, prints what each mode asked of the catalog, and ends with an error when an answer is wrong.

`attach.py /path/to/iceblood` is about several catalogs at once: `init.sql`, `ATTACH`, `USE`, secrets, names with a catalog in
them, views, `READ_ONLY`, a folder beside catalogs, and the server. It takes 20 seconds.

`unchanged.py /path/to/iceblood` checks that a table that hasn't changed isn't sent again, in a session and in the server, and that a change
by another process is seen by the next query, 40 times in a row, with and without ETags. Later statements of a session must start on the
metadata they have while the catalog is asked. Earlier versions, by snapshot, time and a tag that moves, must stay right from query to query.
It takes a minute. `time_unchanged.py OLD NEW` times the current and an earlier version of a table with thousands of snapshots, without a
network's delay.

`s3_tables.py /path/to/iceblood` is about Amazon S3 Tables, whose own call names a table's metadata file sooner than a load does: a table that was
loaded before goes by that call, only the two ends of a new metadata file are read, a new table of the same name or a dropped one is noticed, and
after a refusal tables are loaded as from any catalog. It takes 40 seconds. `time_s3_tables.py OLD NEW` times the first query after a commit with
the delays of S3 Tables and S3. `s3_tables_probe.py` measures those delays on a real table bucket, with reads only; its top says how.

`together.py /path/to/iceblood` checks that the tables of a query are loaded from the catalog in one round trip and each once, also at
snapshots, tags and branches. It takes 5 seconds.

`slow_load.py /path/to/iceblood` checks that a load of a table that takes much longer than usual is sent once more, and only once, and
not at all to a catalog that is slow throughout. It takes 5 seconds.

`lost.py /path/to/iceblood` has the catalog lose the answer to `DROP` and `RENAME`, of tables and views, while another client creates, drops or
renames something of the same name. What the statement says must be true, and the other client's table must stay. It takes 10 seconds.

`overlap.py /path/to/iceblood` checks that a server's first query after a change opens connections to the store before the catalog's
answer has arrived in full, and that a repeat without a change opens none. It takes 10 seconds.

`shared_checks.py /path/to/iceblood` has 24 clients read two tables on 4 engines of a server, which let each other's checks of metadata count,
while another process and a client of the same server insert into them. A query must see every commit that ended before it was sent, with
ETags, without, on S3 Tables and in a folder without a catalog. It takes a minute.

Commits through a REST catalog are in [../writes](../writes/README.md), a real Lakekeeper in [../lakekeeper](../lakekeeper/README.md).

`upserted.py /path/to/iceblood SEED ROUNDS` queries one server while other processes commit upserts (data and equality deletes in one
snapshot), position deletes, updates, compactions, rollbacks and column changes, or replace a table, and compares with DuckDB, also for earlier
snapshots and during a commit. It checks the kept index of deleted keys and planning on metadata that is still being validated. Needs
`pip install moto[server] pyiceberg duckdb`. 100 rounds are about 600 queries and take a minute. With `PLACES=1` in the environment the catalog is
one of S3 Tables: metadata files are found by their place and read by their ends, some are written as other writers might (blanks, other orders of
members, compressed, strings that look like snapshots), calls for a place fail at times, and snapshots are tagged and expire. With `V3=1` the tables are
of format v3, with row lineage and deletion vectors.
