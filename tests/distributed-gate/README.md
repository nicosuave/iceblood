# Checks of distributed queries

For the experimental [distributed queries](../../docs/distributed.md). All start workers on loopback and compare with one node.

| Script | Description |
|---|---|
| `gate.py --binary B --data DIR --queries DIR --out FILE` | TPC-H on two or four workers and on one node with the cores of one worker or of all. Fails on a different result, or on a regression against `--against FILE` |
| `random_queries.py --binary B --seed N` | Random scans, joins, groupings and top-Ns over small tables of several files, with every split forced. `--shuffled` takes away the clustering, `--s3sim PROGRAM` reads from a simulated store |
| `shuffle.py` | Copies a TPC-H lake with its rows in random order, for `gate.py --shuffled` |
| `link.py` | A proxy that adds delay and a bandwidth limit between coordinator and workers, for `gate.py --hop-us` |
| `../benchmark/distributed_*.py ICEBLOOD` | One area each: exchanges, retries, lost workers, deletes, durable queries, writes, S3 recovery against a local double of S3 |
