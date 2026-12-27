# DuckLake

Compares the reader in [pkg/ducklake](../../pkg/ducklake) with DuckDB's `ducklake` extension. The scripts need the Python package `duckdb`,
and for `--postgres` a server on which they may create schemas (`dl1`, `dl2`, .., and `dllive`).

`compare.py ICEBLOOD` writes random catalogs of version 1.0 and 1.1: inlined rows and deletes, delete files and deletion vectors, partitions,
columns that are added, dropped, renamed and widened, merged and rewritten files, files from elsewhere, and expired snapshots, with every
type that DuckLake has. Both engines answer the same queries, now and at older snapshots. 10 rounds take about 40 seconds.

```sh
python3 compare.py ./iceblood --rounds 10
python3 compare.py ./iceblood --rounds 10 --postgres 'host=127.0.0.1 port=5432 user=postgres dbname=lake'
```

`live.py ICEBLOOD` reads a catalog while DuckDB commits to it, with SQLite's rollback journal, with its write-ahead log and on PostgreSQL.
Each snapshot has 10 rows in succession, so an answer that mixes two of them shows.

`hostile.py ICEBLOOD` attaches PostgreSQL servers that break the protocol. Each has to end in an error, without the password in it.
