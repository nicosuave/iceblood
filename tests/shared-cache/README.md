# The cache that a server's engines share

`streams.py` runs queries side by side on `iceblood serve` and compares the answers with those of a server that runs
one query at a time. Then it checks that the shared memory goes away: with the server, when the server is killed, and
when it is killed together with its engines. It needs Linux, `pyarrow` and a remote warehouse, whose store's settings
come from the environment.

```sh
python3 tests/shared-cache/streams.py ./iceblood WAREHOUSE DIRECTORY_OF_SQL_FILES 4
```

[../benchmark/concurrent.py](../benchmark/concurrent.py) measures what this saves.
