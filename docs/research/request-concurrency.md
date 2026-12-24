# Request concurrency

How engines decide how many object-store requests to keep in flight, and what iceblood's controller takes from them. Read in December 2026.

## Problem

Throughput rises with connections until the link is full, then falls. Raw ranged reads from S3 over one client link:

| Connections | MB/s |
|---:|---:|
| 1 | 22 |
| 8 | 81 to 89 |
| 32 | 78 to 91 |
| 64 | 53 to 61 |

A 100 Gbit/s instance needs 200 to 250 requests to fill its link (AnyBlob), so no constant fits both.

## Other engines

| Engine | Policy | Adapts to bandwidth |
|---|---|---|
| DuckDB 2.0 ([async I/O](https://duckdb.org/2026/07/31/asynchronous-io.html)) | `async_threads`, 4 per system thread, at most 256; read-ahead bounded by memory | No |
| AWS CRT (`aws-c-s3`, `s3_client.c`) | Target throughput (10 Gbit/s by default) / 0.4 Gbit/s per connection, at least 10 connections, fixed at creation | No |
| AnyBlob ([Durner et al., VLDB 2023](https://vldb.org/pvldb/vol16/p2769-durner.pdf)) | requests = throughput × (base latency + size × data latency) / size, for the instance's nominal bandwidth; retrieval threads scale with the ratio of processing to retrieval speed | To processing speed, not to the link |
| ClickHouse ([#138259](https://github.com/ClickHouse/ClickHouse/issues/138259), proposal) | Doubles requests in flight, up to 32, while reads wait | No upper-side feedback known. The issue couldn't be fetched for this note; this is from [our ClickHouse research](clickhouse.md) |
| Polars ([`cloud/concurrency`](https://docs.polars.io/api/rust/dev/src/polars_io/cloud/concurrency/knee.rs.html)) | Searches at run time for the knee: the smallest byte budget that delivers 90% of the best bandwidth seen | Yes |

Polars doubles its budget while bandwidth grows by at least 1.25x a round (three ticks of 100 ms), holds the knee, and probes 1.25x every 3 s. Its safeguards: rounds in which the budget didn't bind don't count, growth stops when request lifetime doubles, and a brake lowers the budget by a fifth a round when deliveries collapse. A request budget of 512 and a memory ceiling bound it.

## iceblood

`pkg/objstore/gate.blood`, one controller for all network loops of a pool. Differences from Polars, with reasons:

- **Connections, not bytes.** The loss comes with the number of flows. Reads under 1 MiB count by length, so that small columns may use more connections, as they need to over a long round trip.
- **Starts at 32 connections.** Queries last seconds, so a ramp from a few requests would cost fast links more than starting near the knee costs slow ones.
- **Steps of 1.5x** when searching upwards, accepted at 1.2x the bandwidth. If a step lowers bandwidth by a tenth, the search goes down by halves.
- **Doubles within one round trip** while half of what is in flight arrives in a round trip, which is BBR's window of two bandwidth-delay products. Only before the knee is found.
- **Probes back off** from 3 to 60 s while they find nothing.
- **No loop waits for another**: a loop with no bulk request in flight may always start one.

## Limits

The simulator's `--crowd-conns` lowers the shared bandwidth by the square root of the excess in connections. That fits the measurements at 64 connections; beyond that it is an extrapolation. The limit isn't remembered between processes.

## Delete files requested whole

Delete files whose rows all count are requested whole beside their footers (#493), so units wait for bytes that another worker has requested. #493 was reverted in #636, since queries over large delete files became slower with 16 and more workers. The cause wasn't the requests: taking the first unit off the queue of waiting ones copied all the others with their row bitmaps, under the scan's lock, every 2 ms (`due` in `scan/sched.blood`). They are moved now. 297 MB in 4 delete files at 100 ms, 22 MB/s per connection and 1 GB/s in all, `tests/remote/large_deletes.py`:

| Workers | Footers first | Whole files, copied | Whole files, moved |
|---:|---:|---:|---:|
| 4 | 1,514 ms | 1,060 ms | 1,043 ms |
| 16 | 1,433 ms | 2,365 ms | 1,053 ms |
| 64 | 1,317 ms | 22,000 ms | 1,039 ms |

Tried and dropped: spreading a file's parts over all workers that issue requests, up to each one's part of the limit and until the footer lands. 1,352, 1,172 and 1,166 ms, since fewer bytes leave in the first round trip.
