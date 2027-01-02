# DuckLake

Compares the reader in [pkg/ducklake](../../pkg/ducklake) with DuckDB's `ducklake` extension. The scripts need the Python package `duckdb`,
and for `--postgres` a server on which they may create schemas (`dl1`, `dl2`, .., and `dllive`).

`compare.py ICEBLOOD` writes random catalogs of version 1.0 and 1.1: inlined rows and deletes, delete files and deletion vectors, partitions,
columns that are added, dropped, renamed and widened, merged and rewritten files, files from elsewhere, and expired snapshots, with every
type that DuckLake has, and views that read tables, versions of them and other views. Both engines answer the same queries, now and at older snapshots. 10 rounds take about 40 seconds.

```sh
python3 compare.py ./iceblood --rounds 10
python3 compare.py ./iceblood --rounds 10 --postgres 'host=127.0.0.1 port=5432 user=postgres dbname=lake'
```

`encrypted.py ICEBLOOD SEED N` asks N random queries of larger tables in encrypted files: several row groups and many pages per column chunk,
every codec, both page versions, delete files, partitions and a column added later.

`writes.py ICEBLOOD SEED STEPS` changes tables at random with iceblood and compares what both engines then read with the same changes of
tables in DuckDB's memory: rows, filters and older snapshots. With `--mixed` DuckDB makes half of the changes, with `--duckdb` all. 30 steps
take about 20 seconds. `--postgres` and `--mysql` take a server on which it may create a schema or a database (`lake_writes_..`). DuckDB's extension can't read
catalogs in MySQL, so there iceblood's own answers are compared.

```sh
python3 writes.py ./iceblood 1 30 --mixed
python3 writes.py ./iceblood 1 30 --postgres 'host=127.0.0.1 port=5432 user=postgres dbname=lake'
```

`writers.py ICEBLOOD SEED SECONDS` has six processes create one catalog and then change it at once, and counts what has to be there,
with `--duckdb` beside two of DuckDB's. It takes the same servers.

```sh
python3 writers.py ./iceblood 1 20 --mysql 'host=127.0.0.1 port=3306 user=root password=..'
```

`transactions.py ICEBLOOD` holds transactions over several tables open in an iceblood server while other processes write to the catalog, and has
DuckDB read what they commit. It takes the same servers.

`races.py ICEBLOOD [NAME..]` lets another writer commit while one statement runs, after it has read the table and before its own commit. The
statement waits for a file over HTTP meanwhile, so the order is the same each time. It takes the same servers.

`beside.py ICEBLOOD --postgres ..` changes a catalog while a transaction of DuckDB is open that its change conflicts with. DuckDB's `COMMIT` has to be
refused, which it decides by what iceblood wrote to `changes_made`.

`live.py ICEBLOOD` reads a catalog while DuckDB commits to it, with SQLite's rollback journal, with its write-ahead log and on PostgreSQL.
Each snapshot has 10 rows in succession, so an answer that mixes two of them shows.

`crashes.py ICEBLOOD` lets several processes write to a catalog at once, SQLite's own among them, and kills a write at each of its system calls
(with `strace`). Every change that was reported as done must be there, and SQLite, DuckDB and iceblood must find the state before or after it.

`during_checkpoint.py ICEBLOOD` reads a catalog in a DuckDB file while DuckDB writes a checkpoint of it, and the files that a crash would leave then.

`codecs.py ICEBLOOD` compares rows that are inlined in catalogs in DuckDB files, with each of DuckDB's codecs, in blocks of 16 and 256 KiB
and with texts longer than a block.

`checkpoints.py ICEBLOOD` has DuckDB change a catalog in a DuckDB file at random and write checkpoints of it, and compares what both engines
read, from the file and from the logs beside it. It takes about a minute.

`hostile.py ICEBLOOD` attaches PostgreSQL servers that break the protocol. Each has to end in an error, without the password in it.
