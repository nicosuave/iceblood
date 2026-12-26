# Object storage reads and caching

As of 24 December 2026. How S3 treats client connections, how SDKs and engines read from it, and what iceblood lacks: connection setup, reuse, hedging, HTTP versions, request sizes, and caches of data, metadata and results. Status per technique is in [research.md](../research.md#object-storage-connections-and-caches). How many requests to keep in flight is a subject of its own.

**In short**

- **Handshakes are 20% to 54% of a cold query at 100 ms RTT.** Iceblood dials when a request is due, in two or three dependent waves of 2 RTT each: metadata, data, and the other workers' loops.
- **Dialing early is the only remedy on S3.** It issues no session tickets and negotiates neither HTTP/2 nor HTTP/3, so no protocol feature shortens the handshake.
- **The bucket needn't be known.** A connection to the regional endpoint serves every bucket of the region, so it can be opened while the catalog still answers.
- **Idle connections last 6 s, unused new ones 23 s.** Pools with the usual 90 s idle timeout hold dead connections.
- **Results of repeated queries can be cached exactly.** Iceberg snapshots give the invalidation that other engines have to build.

- [Ranking](#ranking)
- [S3 connections, measured](#s3-connections-measured)
- [Handshakes in iceblood, measured](#handshakes-in-iceblood-measured)
- [Connection pools](#connection-pools)
- [DNS](#dns)
- [Hedging and timeouts](#hedging-and-timeouts)
- [Range sizes and coalescing](#range-sizes-and-coalescing)
- [Pipelining, HTTP/2 and HTTP/3](#pipelining-http2-and-http3)
- [Data and metadata caches](#data-and-metadata-caches)
- [Result caches](#result-caches)
- [Limits](#limits)

**Sources.** Read in source: hyper-util 0.1.22, reqwest 0.13.5, object_store 0.14.3, polars-io 0.55.2, lance-io 15.0.0, vortex-io 0.99.0, opendal-layer-hedge 0.60.0, foyer-memory 0.22.6, aws-smithy-runtime 1.17.2, iceblood 7347d8d. Read as pull request descriptions only: aws-c-s3 and DuckDB's httpfs. Papers and vendor posts are quoted for their authors' numbers. "Measured" means here, by the scripts named.

## Ranking

By expected gain for remote Iceberg tables. Rows 1 to 4 share the bound measured below: together they can save at most what free handshakes do.

| | Technique | Source | Expected effect | Cost or risk |
|---:|---|---|---|---|
| 1 | Dial storage connections during catalog and metadata requests | Ours | 2 RTT for each handshake wave avoided | Unused handshakes cost CPU; must count towards the in-flight limit |
| 2 | One idle pool for all worker loops | hyper-util | 2 RTT with several workers | A lock at checkout, not per read |
| 3 | Key connections by region instead of bucket | RFC 9113 9.1.1, applied to HTTP/1.1 | Lets 1 start before `loadTable` returns; reuse across tables | Certificate must cover the host; untested with signatures |
| 4 | Race a dial against connections that become free | hyper-util | Up to 2 RTT for each request that dials | Spare connections, which the pool keeps |
| 5 | Result cache in `serve` | Dremio, Databricks | Repeated queries need one validation request | Key must cover everything that changes an answer |
| 6 | Background DNS refresh, shared by loops | Polars | Removes a blocking lookup from the event loop | Stale addresses, bounded |
| 7 | Hedge on a different address | S3 guidelines | Tail latency | Needs the peer address per connection |
| 8 | Pipeline small ranges | Ours | Half the time for small ranges once connections are scarce | Head-of-line blocking, retries of several requests |
| 9 | Latency-aware cache admission and eviction | Cloud OLAP cache study | Only where the working set exceeds the cache | |

## S3 connections, measured

`tests/remote/s3_probe.py`, unsigned requests to public buckets in us-east-1 through an HTTP proxy, which adds latency but passes TLS through (the certificate is Amazon's). Idle timeouts differ by host behind the same proxy (S3 Tables' API 30 s, STS over 45 s), so they are the servers'.

| Property | Result |
|---|---|
| TLS | 1.3 |
| Session tickets | None on 12 of 12 connections. TLS 1.2 doesn't resume either. Same in us-west-2, eu-west-1, eu-central-1 and ap-southeast-1, on fewer connections |
| ALPN, offered `h2` and `http/1.1` | `http/1.1` |
| Idle after a response | Closed after 6.0 s (6.0 s in us-west-2, 6.2 s in eu-central-1) |
| Idle after the handshake, no request sent | Closed after 23.0 s |
| Requests per connection | `Connection: close` on the 100th response. [Independently observed](https://buddhike.substack.com/p/tune-http-connection-pool-for-s3) as about 100 |
| Regional endpoint, `Host` of two different buckets, and path style, on one connection | 206 for each |
| Bucket of another region | 301 with `x-amz-bucket-region` |
| Certificate of the regional endpoint | SAN includes `*.s3.<region>.amazonaws.com` |
| Several ranges in one `Range` header | Ignored: 200 with the whole object |
| Pipelined requests | Served in order |

For comparison, STS and the S3 Tables API send one ticket (54,000 s) with `max_early_data_size` 0. Resuming cut the bytes received from about 5.1 KB to 0.4 KB and saves verifying the chain, but in TLS 1.3 a resumed handshake without early data takes the same round trip.

A new connection's first request took 65 ms against 53 ms for its second. One project reports [100 to 150 ms falling to 30 ms over a connection's first second](https://github.com/scttfrdmn/lith/pull/386). That didn't reproduce here: over 12 new connections, the median by request number went from 67 ms to 53 to 59 ms at once.

## Handshakes in iceblood, measured

`tests/remote/connections.py`: a TLS store with S3's connection limits, 20 ms to answer, and a relay that delays each direction by half an RTT and a new connection's first bytes by one. Bandwidth isn't limited and TCP slow start isn't simulated. "Free" means the same query with handshakes that cost no round trip. RTT 100 ms, medians of 3, main at 7347d8d.

| Table | Workers | Cold | Free handshakes | Difference | Connections opened, in RTT after the first wave |
|---|---:|---:|---:|---:|---|
| 1 file | 1 | 0.81 s | 0.42 s | 4.0 RTT | 3 at 0, 1 at 3.2 |
| 1 file | 4 | 1.02 s | 0.47 s | 5.5 RTT | 3 at 0, 1 at 3.3, 2 at 6.5 |
| 8 files | 1 | 1.04 s | 0.63 s | 4.1 RTT | 3 at 0, 15 at 3.3 |
| 8 files | 4 | 1.11 s | 0.62 s | 4.9 RTT | 3 at 0, 15 at 3.3, 6 at 6.7 |
| 300 small files | 1 | 1.75 s | 1.39 s | 3.6 RTT | 3 at 0, 132 at 5.9, 121 at 6.4 |
| 300 small files | 4 | 1.73 s | 1.39 s | 3.5 RTT | 3 at 0, 253 at 6.0 |

Each wave is a dependency: data files are known only after metadata. The third wave with four workers is avoidable without any prediction, since loop 0 holds idle connections that the other loops can't use. The first query is slower with four workers than with one for that reason.

With [#371](https://github.com/nicosuave/iceblood/pull/371), which spreads opening requests over loops, the same three queries at four workers still differ by 5.5, 3.9 and 2.8 RTT.

These tables are in a folder. A REST catalog adds a wave for its own host, before storage.

**Proposed order of events:** resolve and dial the catalog and `s3.<region>.amazonaws.com` at once, where the region follows from the table bucket's ARN, the signing region or the secret. Keep opening connections while manifests are in flight, up to the smaller of the expected files and the in-flight limit's start. Dial replacements when a connection nears its 100th request and more are queued. In an interactive session the next statement comes after more than 6 s, so dial when it is submitted, concurrently with planning. A server can hold a few unrequested connections and replace them before 23 s; that costs no S3 request.

## Connection pools

| Client | Reuse | Dial against reuse | Idle timeout |
|---|---|---|---|
| hyper-util, under object_store, Polars and DataFusion | One pool per client, by scheme and authority | Races both; the loser's connection goes to the pool | 90 s by default, also in reqwest |
| DuckDB httpfs | On by default since [#343](https://github.com/duckdb/duckdb-httpfs/pull/343): 1.9x to 3.0x throughput over TLS by its authors | Not read | Not read |
| iceblood | Per worker loop, by host and port | A request waits for the connection it dials | None; a closed connection is noticed when it is next used or polled |

Reusing one connection for several buckets goes beyond these pools, which key by authority. It isn't defined for HTTP/1.1. The rule to copy is HTTP/2's: the certificate has to be valid for the new host, and 421 means to open another connection. `*.s3.<region>.amazonaws.com` doesn't cover bucket names with dots. Only AWS's own endpoints should be pooled this way, never a host from table metadata.

[httpfs #555](https://github.com/duckdb/duckdb-httpfs/pull/555) (open) finds S3 front ends with an MSS of 1412 next to others with 8228: 13 of 113 connections from one host in us-east-1. This matters on jumbo-frame networks only and is row R25.

## DNS

Polars keeps one cache per process: 5 s TTL, then the old addresses for up to 300 s while a single background task refreshes them, and a lookup repeated after 500 ms without an answer. Iceblood shares one lookup between the event loops of a pool, with the same 5 s, and a second loop repeats it after 300 ms. The resolver still runs on the event loop that asks, so a loop with requests in flight accepts addresses up to 60 s old.

glibc repeats a lost packet after 5 s, and with the `ndots:5` of Kubernetes pods it tries every search domain before the name of a bucket: 10 packets a lookup with four domains. `iceblood` sets `RES_OPTIONS="ndots:2 timeout:1 attempts:5"` unless the variable is set. A name with fewer than two dots still goes through the search domains first, and any other name does if it doesn't exist as it stands.

## Hedging and timeouts

| Source | Trigger | Bound |
|---|---|---|
| [S3 guidelines](https://docs.aws.amazon.com/AmazonS3/latest/userguide/optimizing-performance-design-patterns.html) | Requests under 512 KB: after 2 s, then 4 s. Fixed sizes: slowest 1%. Over 128 MB: slowest 5% by throughput | New connection and DNS lookup for each retry |
| [aws-c-s3 #736](https://github.com/awslabs/aws-c-s3/pull/736), open, opt-in for GET | p90 of the warm-up, at least 1 s, then towards mean TTFB + 700 ms; raised when over 0.1% time out | 0.05 token per success, 1 per hedge, negative balance allowed. The attempt is cancelled and resent |
| OpenDAL `HedgeLayer` | Fixed, 5 s by default | One extra attempt; covers opening a stream, not its body |
| aws-smithy-runtime | Body under 1 byte/s, checked over 1 s after a grace period | Fails the request, no duplicate |
| [AnyBlob](https://www.vldb.org/pvldb/vol16/p2769-durner.pdf) | Reports that under 5% of 16 MiB requests take over 600 ms | |
| iceblood | 2 × mean + 4 × deviation of TTFB, at least 50 ms; longer on a busy link; also inside bodies | One in 20 requests, none for 1 s after a 503 |

Iceblood's policy is the most complete of these: it hedges inside bodies, resumes under `If-Match`, and distinguishes a full link from a stuck connection. Two differences are worth closing. Its duplicate goes to any idle connection, which may lead to the same front end, where S3 recommends a new address. An idle connection to another address is better than either, since it needs no handshake. The 50 ms floor is far more eager than AWS's 700 ms over the mean; whether that spends the budget on ordinary variance can only be told on real S3.

## Range sizes and coalescing

| Reader | Gap read through | Largest request |
|---|---:|---:|
| object_store `coalesce_ranges` | 1 MiB | None; 10 in parallel |
| Vortex, object storage | 1 MiB | 16 MiB |
| Lance | 64 KiB, the block size of cloud stores | |
| Polars | | 64 MiB by default, 8 MiB for random access |
| AnyBlob | | 8 to 16 MiB is cost-throughput optimal |
| iceblood | 64 KiB, up to a round trip's bytes when connections are short | 8 MiB |

Fixed gaps of 1 MiB suit row groups read almost whole. For a few columns of a wide table they read far more than is wanted, so R1's policy stands.

Measured on one warm connection through the proxy: 16 KiB 54 ms, 256 KiB 66 ms, 1 MiB 66 ms, 4 MiB 100 ms, 8 MiB 151 ms. 8 MiB over open connections took 311 ms on one, 268 on two, 237 on four and 214 on eight. The two series disagree on a single connection, 151 against 311 ms, since the second one uses each connection for its second request, when its congestion window is still small. So the gain from splitting shrinks as connections warm up. It is worth it only over connections that are already open and idle, which is what #371's `fan_out` does.

## Pipelining, HTTP/2 and HTTP/3

- **Pipelining.** Eight 100-byte ranges on one S3 connection took 438 ms one after another and 219 ms sent together. S3 handles them in sequence, so only network round trips are saved, not its processing time. For 32 ranges of 64 KiB from cold, pipelining over 8 connections took 469 ms against 637 to 658 ms; over 16 or 32 connections there was little or no difference. It helps when ranges outnumber connections, as with footers under a limit of 8 to 32 on a client link. No client read here uses it, so treat it as an experiment.
- **HTTP/2: who offers it.** By ALPN, December 2026. HTTP/1.1 only: S3, S3 Tables, STS, Azure Blob and Data Lake Storage, OneLake. HTTP/2: Glue, R2's catalog and custom domains, Databricks, Fabric's API, Snowflake. HTTP/2 and HTTP/3: Google Cloud Storage, BigLake, CloudFront. R2's S3 endpoint wasn't tested.
- **HTTP/2: built, measured, dropped.** A client in Blood (PR 1397) ran under the request loop, with streams in place of connections for calls and for reads of up to 256 KiB (PR 1412, not merged). Against Google Cloud Storage at 6.9 ms RTT, medians of 5, HTTP/1.1 against HTTP/2 in ms:

  | Reads | Cold | Warm |
  | --- | --- | --- |
  | 200 x 1 KiB | 241 / 200 | 141 / 109 |
  | 200 x 8 KiB | 220 / 216 | 85 / 154 |
  | 100 x 32 KiB | 139 / 180 | 92 / 130 |
  | 100 x 64 KiB | 184 / 231 | 128 / 164 |
  | 50 x 128 KiB | 183 / 177 | 140 / 154 |
  | 25 x 256 KiB | 183 / 181 | 139 / 148 |

  Client CPU fell by 30 to 50%. Whole queries in the simulator became slower. They were level once a stream was used only where no HTTP/1.1 connection was open and idle, and only for as many bytes as the congestion window of a new connection holds. That rule also gained nothing for `loadTable` calls to an HTTP/2 catalog. What HTTP/2 saves is the wait for handshakes, which `Loop.dial_ahead` and late binding already hide, while one TCP flow has one congestion window and the server queues its streams. Worth another look if a store limits connections, or offers HTTP/2 only.
- **HTTP/3.** S3's responses have no `Alt-Svc` header. On fast links [QUIC falls behind HTTP/2 above about 600 Mbit/s](https://arxiv.org/html/2310.09423v2), by up to 15.7% in lightweight clients and 45.2% in Chrome, from receiver-side packet processing. It would need QUIC in Blood: packet protection, loss recovery, congestion control and batched UDP. The round trip it saves at connect is one that dialing ahead hides too.

## Data and metadata caches

A cached range saves α + β × size. The [comparison of 22 replacement policies](https://arxiv.org/abs/2611.33977) fits α ≈ 45 ms and β ≈ 12 ms/MiB. By that model a 16 KiB footer saves 45 ms and an 8 MiB range 141 ms, so per byte the footer is worth about 160 times as much. Findings that bear on iceblood:

- **Size-aware scores win.** GDS and GDSF variants lead on object hits; Cacheus and S3-FIFO on bytes, by filtering out objects that are never reused. The authors' LARA has the best mean rank for latency saved (2.0).
- **Weigh latency only where size is already in the score.** It improved GDS and GDSF and made LFU-DA worse, which then protects large objects.
- **What iceblood does.** Metadata and data have separate budgets, which captures much of the difference between them. Within the data cache SLRU ignores size.

**Disk cache.** It stays opt-in: reads from S3 over many connections outrun many disks. Its bypass compares the disk's bytes per second with the link's. For a range below a few hundred KiB the comparison should be of time: a disk at 125 MB/s delivers 64 KiB in half a millisecond, against tens of milliseconds from S3. A disk cache for metadata alone, also opt-in, would avoid round trips without putting data reads on a slow disk. Manifests and Parquet files never change under their names, so only the table's current metadata location needs a request.

**Distributed caches.** [ClickHouse Cloud's](https://clickhouse.com/blog/building-a-distributed-cache-for-s3) reads through nodes in the same zone, chosen by consistent hashing. It is closed source and needs a fleet.

## Result caches

Repetition in Amazon's [Redshift fleet](https://vldb.org/pvldb/vol17/p3694-saxena.pdf): in half of the clusters 80% of queries repeat an earlier one exactly. The result cache serves about 20% of all queries; of the repeated ones it misses, concurrent writes to a table account for about 30% and functions such as `CURRENT_DATE` for 24%.

| Engine | Key | Invalidation | Limits |
|---|---|---|---|
| [Dremio](https://www.dremio.com/blog/query-results-caching-on-iceberg-tables/) | Logical plan with views and UDFs expanded, snapshot ids and `metadata.json` paths, user | New key per snapshot | 20 MB a result, no volatile functions, no non-Iceberg sources without a reflection. 10% to 50% of a project's queries served |
| [Databricks](https://docs.databricks.com/aws/en/sql/user/queries/query-caching) | Not documented; same user only | On table changes | 24 h, UDFs only if `DETERMINISTIC` |

Snapshot ids alone aren't enough: a schema change needn't create a snapshot, hence Dremio's metadata path.

For `iceblood serve`, a hit still needs the current metadata location of each table, which `Pool.validate` already checks with conditional requests. The key has to hold the bound plan, parameters, session settings that affect results (time zone, `--without`), each table's metadata location and the caller's grants. Exclude volatile functions, `nextval`, samples without a seed, plain files without a strong ETag, and statements in a transaction with uncommitted changes. Benchmarks have to run with it off.

## Limits

- Signed requests, table buckets, access points and S3 Express weren't tested. An invented table bucket's host got 400 over the regional connection, which shows neither that it works nor that it doesn't.
- The probe ran from one place, in one hour, through a proxy. Timeouts and limits are S3's current behaviour, not documented guarantees, so code should adapt to them, not depend on them.
- The proxy ends TCP, so congestion windows and slow start towards a client weren't measured.
- S3 only for connection behaviour. Azure and R2 weren't probed, and Google Cloud Storage only for ALPN.
- aws-c-s3 #736 and httpfs #555 are open and may change.
