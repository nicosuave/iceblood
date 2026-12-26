# A real Apache Polaris

Runs iceblood against [Apache Polaris](https://polaris.apache.org), with moto as the store. It is run by hand.

1. Unpack `polaris-bin-1.7.0.tgz` from https://archive.apache.org/dist/polaris/1.7.0/ (413 MB). It needs Java 21.
2. `pip install -r ../requirements.txt`
3. `./up.sh path/to/polaris-bin-1.7.0` starts everything and stays until you interrupt it. It uses ports 8191, 8192 and 9210.
4. When it says "ready", run `./all.sh path/to/iceblood` in another shell. It takes a minute and ends with an error if a check fails.

`all.sh` sets the catalog up with an `init.sql`, then runs `changes.py` of [../lakekeeper](../lakekeeper/README.md) and
`dml_random.py`, `ddl_random.py` and `writers_race.py` of [../writes](../writes/README.md).

`transactions_http.py` commits and rolls back a transaction over two tables through `iceblood serve`.

`storm.py` has many writers change one table through `lossy.py`, a proxy that loses, delays and refuses a third of all
commits, while one writer in seven is killed. No row may be lost or doubled, and no file that the table names may be gone.
Then the writers move money between accounts, in transactions over three tables that must agree at the end.
Start `python3 lossy.py 8291 http://127.0.0.1:8191 0` first; `all.sh` does that itself. Its first run left a table that nobody
could read: a commit whose answer got lost was taken for a failure, and its files were removed.

`picks.py` races two cherry-picks of one snapshot with an expiry that wants to remove it, through the same proxy. The snapshot's rows
must be added at most once and stay readable.

`replaced.py ICEBLOOD SEED [ROUNDS [STEPS]] [--trino]` replaces tables again and again, alone and in transactions, with other columns, partitions and
versions, between changes of their rows. DuckDB says what is right; iceblood and PyIceberg read each state, Trino and DuckDB's iceberg extension the
last one. `replaced_race.py ICEBLOOD WRITERS EACH` has writers replace one table and insert into it at once, and follows each statement through
the snapshots. Both take the environment that `all.sh` sets, with `AWS_ENDPOINT_URL=http://127.0.0.1:9210` and the keys `test`, and run with any other
REST catalog too, such as that of `gravitino-iceberg-rest-server` from archive.apache.org. 45 tables take 3 minutes.

The first run, on 2026-12-23, found two mistakes that other catalogs had let pass: `ALTER TABLE` back to columns that the table
once had was refused, and so was `DROP SCHEMA IF EXISTS` of one that isn't there.
