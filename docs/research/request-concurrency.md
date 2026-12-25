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
- **Starts at 32 connections.** Queries last seconds, so a ramp from a few requests would cost fast links more than starting near the knee costs slow ones. Over a round trip of more than 40 ms it starts with as many more, up to 96, but no more than carry 128 MiB: connections wait longer for their answers there, and a query has fewer round trips in which to find out.
- **Steps of 1.5x** when searching upwards, accepted at 1.2x the bandwidth. If a step lowers bandwidth by a tenth, the search goes down by halves.
- **A raise is refused only by whole rates**, taken over as many bytes as are in flight, or 1 s. Requests that start together end together, so a 100 ms sample of requests that take 200 ms sees the rush or the lull between them. If the rate to beat came from such a sample, it is taken again before the two are compared. A raise is still accepted after 100 ms. Before, the limit stayed at 32 for 3 s on some links that 256 connections didn't fill.
- **Doubles within one round trip** while half of what is in flight arrives in a round trip, which is BBR's window of two bandwidth-delay products. Until the first measurement ends, a quarter suffices. Only before the knee is found: a later probe that gains goes on in steps of 1.5x, as doubling leapt from 120 over a knee of 100 to 256 and forgot the better limit.
- **Probes back off** from 3 to 60 s while they find nothing.
- **No loop waits for another**: a loop with no bulk request in flight may always start one.

## Limits

The simulator's `--crowd-conns` lowers the shared bandwidth by the square root of the excess in connections. That fits the measurements at 64 connections; beyond that it is an extrapolation. `--rtt-us` adds two round trips of handshakes to a new connection and lets its window grow from ten segments as in slow start, without loss. The limit isn't remembered between processes.

## Tried and dropped

**Delete files requested whole beside their footers** ([#493](https://github.com/nicosuave/iceblood/pull/493), reverted in #636), in parts of half a round trip's bytes. 297 MB in 4 delete files at 100 ms, 22 MB/s per connection and 1 GB/s in all, `tests/remote/large_deletes.py`:

| Workers | Footers first | Whole files | Whole files, waiting units moved |
|---:|---:|---:|---:|
| 4 | 1,526 ms | 1,060 ms | 1,046 ms |
| 16 | 1,428 ms | 2,365 ms | 1,052 ms |
| 64 | 1,335 ms | 22,000 ms | 1,042 ms |

With many workers, units wait for parts that others have requested. Taking one off that queue copied all the others with their row bitmaps, under the scan's lock, every 2 ms (`due` in `scan/sched.blood`). They are moved now.

It is slower on EC2 all the same, most of all with large delete files. The limit isn't what holds them back. The worker that opens a file sends all of its requests, over its own share of the connections (16 of 256 with 16 such workers), while main reads the file's row groups from all workers that issue requests.

**The same with the parts in a queue** that every worker with a free connection takes from, until the file's footer lands and the row groups read the rest. In the simulator 3% faster than main, on EC2 slower. The cause wasn't found: delete files finished later, with fewer requests in flight. Together the variants would save one round trip at most.
