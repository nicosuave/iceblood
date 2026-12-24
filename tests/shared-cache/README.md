# The cache that a server's engines share

`streams.py` runs queries side by side on `iceblood serve` and compares the answers with those of a server that runs
one query at a time. Then it checks that the shared memory goes away: with the server, when the server is killed, and
when it is killed together with its engines. It needs Linux, `pyarrow` and a remote warehouse, whose store's settings
come from the environment.

```sh
python3 tests/shared-cache/streams.py ./iceblood WAREHOUSE DIRECTORY_OF_SQL_FILES 4
```

`crossing.py` runs pairs of queries on two engines, each of which filters on the column that the other one delivers. It
fails if one of them waited for the other's fetch until its patience ended (3 s). It makes its table, serves it with
`s3sim` at 20 to 80 ms a request, and takes about 20 s. It needs `numpy` too, and `ICEBLOOD_TESTS` and `S3SIM` as
[../nested](../nested/README.md) does.

```sh
S3SIM=./s3sim python3 tests/shared-cache/crossing.py ./iceblood
```

`private.py` reads twenty columns of 32 MB once each and fails if an engine then holds more than 300 MB of private
memory. It needs the same as `crossing.py`.

```sh
S3SIM=./s3sim python3 tests/shared-cache/private.py ./iceblood
```

The protocol between the engines is also [model-checked](../../docs/verification.md).

[../benchmark/concurrent.py](../benchmark/concurrent.py) measures what this saves.
