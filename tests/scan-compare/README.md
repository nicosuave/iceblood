# Answers and bytes read

Compares iceblood with DuckDB on Iceberg tables over the simulated S3 store, in answers and in bytes read. The
tables are small and made to have what a scan can get wrong: page indexes, nulls at page edges, long strings, wide
decimals, equality deletes, partitions, nested columns.

```sh
blood build s3sim_app.main --release -o s3sim && blood build iceblood.main --release -o iceblood
export S3_DIR=$PWD/s3root BIN=$PWD/iceblood
for g in tests/scan-compare/generators/*.py; do python3 $g; done
./s3sim $S3_DIR &
tests/scan-compare/all.sh small
```

- `generators/`: one script for each table. All but `d.py` start by running the beginning of `d.py`.
- `queries/`: 355 queries. The first letter names a set, and `all.sh` says which tables each set is for. The sets b, e, f, h, n
  and z are for TPC-H tables too and are not in `all.sh`.
- `run.sh LAKE 'GLOB'`: runs queries on one lake in both engines and prints time and bytes for each.
- `cmp.py DIR`: compares the answers that `run.sh` left in DIR, row by row in order.
- `all.sh [small]`: all of it: 255 queries on the small tables in about 80 seconds, and 101 on TPC-H without `small`.

For the TPC-H sets, `apps/bench` makes the tables: `./bench make --sf 10 --root $S3_DIR dated deletes` and
`./bench make --sf 1 --root $S3_DIR small`. `SF=1` uses scale factor 1 for all.

The first run after a while reads the files from disk, so don't take times from it. More bytes than DuckDB isn't an
error here, only a number to look at; `apps/bench` is what fails on it.
