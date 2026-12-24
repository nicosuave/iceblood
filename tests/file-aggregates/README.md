Scripts for the prototype of docs/research/file-aggregates.md. `mk.py` makes the tables under `$ICEBLOOD_TESTS/buckets`. Then serve them with
`s3sim --port 9111 $ICEBLOOD_TESTS/buckets`, set its latency to 20 ms (`curl -X POST 'http://127.0.0.1:9111/_sim/set?latency-us=20000&total-mbps=600'`)
and set `AWS_ENDPOINT_URL`, a key, a secret and a region.

- `commits.py BIN`: a query after each of 20 commits, with and without entries, and whether the answers agree
- `over.py BIN`: what making entries costs queries that never come again
- `delta.py BIN`: finding the rows that a new equality delete takes
- `rand.py BIN SEED SESSIONS`: random groupings over random snapshots against DuckDB
