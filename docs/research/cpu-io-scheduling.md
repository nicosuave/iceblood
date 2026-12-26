# CPU and I/O scheduling

What this says of iceblood was so when it was written. Idle workers block since, units at a scan's end are split, and `iceblood serve` lowers the priority of long queries: H1, H2, H6 and H7 in [research.md](../research.md) are current. For many queries at once see [Many clients: scheduling](serve-scheduling.md).

As of 24 December 2026. How other engines schedule CPU work apart from remote I/O, and what iceblood's scan scheduler (`pkg/scan/sched.blood`) lacks. Status per technique is in [research.md](../research.md#worker-and-io-scheduling). The controller for requests in flight has a write-up of its own; here it matters only where it meets the CPU side.

**Conclusions**

- **Block idle workers instead of polling.** A worker with nothing to do sleeps 50 µs and rescans every scan's state under its mutex. On a link-bound scan, 16 workers use 2.7 times the CPU of one for the same elapsed time. Lengthening that sleep to 2 ms removes two thirds of the extra CPU without changing elapsed time.
- **Grow workers with decodable work.** Cores are a ceiling. On an 88 MB/s link one worker is as fast as sixteen; at 600 MB/s three are 1.4 times as fast as one. ClickHouse, Trino, StarRocks and (as an option) Velox grow the scan's concurrency at run time. iceblood starts every worker for every scan.
- **Separate socket service from decoding.** Each worker owns its connections, so it can't receive while it decodes, and connections are divided by the worker count. DuckDB, ClickHouse and StarRocks have separate I/O pools; AnyBlob moves threads between retrieval and processing.
- **Share cores between queries at run time.** ClickHouse and Trino hand out CPU slots that a blocked thread gives back. A static division at query start is wrong as soon as another query starts or ends.
- NUMA placement, pinning and io_uring come later: they pay on large machines, or on links much faster than TLS allows here.

**Evidence.** "Source" means that we read the code at the commit below. "Authors" marks a claim or measurement by an engine's or paper's authors that we did not reproduce. Papers were read as extracted text, so numbers that appear only in figures are left out. "Measured" is ours.

| Engine | Commit | Read |
|---|---|---|
| DuckDB | `5b661ff8e667588a116d806a71af2db925c53e12` (main), compared with v2.0.1, `8d78114e90a53823803660bf821f6073ac87da8c` | `src/parallel/{task_scheduler,task_scheduler_pool,scan_read_ahead,scan_affinity_queue}.cpp`, `src/main/config.cpp` |
| ClickHouse | `b011316de4e8d4dbda767ce970763bb5b5327fb7` | `src/Processors/Executors/Runtime/V1/`, `src/Common/ConcurrencyControl.cpp`, `src/Interpreters/getEffectiveMaxThreads.cpp`, `src/Processors/Formats/Impl/Parquet/ReadManager.cpp` |
| StarRocks | `eb49c8d252ae31e7a8767181b6713e3d2b749e36` | `be/src/exec/pipeline/scan/connector_scan_operator.cpp`, `pipeline_driver_queue.cpp`, `pipeline_driver_poller.cpp` |
| Trino | `cd897675c25ae6893a15c872c4d56958aebc06fd` | `core/trino-main/src/main/java/io/trino/execution/executor/` |
| Velox | `26ce8ec63c10e2d56b96d2554adcbb0b7f24b634` | `velox/exec/ScaledScanController.cpp`, `TableScan.cpp`, `velox/core/QueryConfig.h` |
| DataFusion | `536bc4a6dec9901b005e36e42dde4014a57d52f2` | `datafusion/datasource/src/morsel/mod.rs`, `file_stream/` |

## Ranking

By expected gain for cold and warm scans of remote tables. Gains marked "judgement" are not measured.

| | Technique | Expected gain | Effort | Loses when |
|---:|---|---|---|---|
| 1 | [Idle workers block and are woken one per unit of work](#1-blocking-idle-workers) | Measured: up to 42% of CPU time at 16 workers on a slow link, 19% on a fast one; no gain in elapsed time on 3 cores | Small for workers without requests, medium for those blocked in a poll | Wake-up latency (about 50 µs, judgement) exceeds the unit: tiny local units |
| 2 | [Workers grow with undecoded bytes](#2-worker-count-per-scan) | The rest of the extra CPU; startup of short queries; fewer connections and split units | Medium | Growth is slower than arrival: the first round trip after a filter lands everything at once |
| 3 | [Receiving independent of decoding](#3-receiving-apart-from-decoding) | No gain in a trial with 3 workers up to 700 MB/s | Large: who owns a connection changes | One thread can't receive and decrypt the whole link |
| 4 | [CPU slots shared by running queries](#4-cpu-slots-between-queries) | Judgement: p50 and p99 latency with more queries than cores | Medium in one process, large across engine processes | One query at a time |
| 5 | [Read-ahead held to what the CPU consumes](#5-balancing-retrieval-with-processing) | Memory, not time | Small, on top of the request controller | Selectivity changes within the scan |
| 6 | [Shrinking units at the end of a scan](#6-morsel-size) | Judgement: tail of scans with few, large row groups | Small: `split_unit` exists | Row groups without page indexes |
| 7 | [Time slices and priority decay](#7-time-slices-and-priorities) | Latency of short queries beside long ones | Medium; needs 4 | Few queries |
| 8 | [Queues with affinity to cached bytes and NUMA node](#8-affinity-numa-and-pinning) | Authors: 1.57 and 2.40 times on four-socket machines | Large | One socket; cold data |
| 9 | Pinning | Unknown below 64 threads | Small | Other processes on the machine |
| 10 | io_uring | Authors: 1.1 times over epoll as a drop-in | Medium, Linux only | TLS and decoding dominate, as here |

## Measured on iceblood

Commit c297502, release build. `sum(l_extendedprice * l_discount)` with a filter on `l_quantity` over TPC-H SF5 `lineitem`: 30 files, 150 MB read, cold, from SQL. Simulated S3 over HTTPS, engine limited to 3 cores of an Intel Xeon at 2.3 GHz, the store and nginx on the fourth. Medians of 4 or 5 runs in random order; every run gave the same answer. Script: [`tests/remote/workers.py`](../../tests/remote/workers.py). "2 ms sleep" is a trial build in which `50_000` in the idle branch of `work` is `2_000_000`; it is not proposed as the fix.

**Link-bound: 88 MB/s in total, 22 MB/s a connection, 30 ms to first byte**

| Workers | Elapsed ms | CPU ms | Context switches | Requests | CPU ms, 2 ms sleep | Switches, 2 ms sleep |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1942 | 536 | 3,496 | 93 | 529 | 3,502 |
| 2 | 1947 | 584 | 6,067 | 93 | 580 | 4,010 |
| 4 | 1943 | 716 | 18,714 | 93 | 593 | 5,996 |
| 8 | 1947 | 1030 | 45,684 | 93 | 692 | 9,782 |
| 16 | 1961 | 1425 | 116,298 | 119 | 824 | 16,036 |

**600 MB/s in total, 90 MB/s a connection, 20 to 40 ms to first byte**

| Workers | Elapsed ms | CPU ms | Context switches | CPU ms, 2 ms sleep | Switches, 2 ms sleep |
|---:|---:|---:|---:|---:|---:|
| 1 | 629 | 464 | 2,088 | 461 | 2,174 |
| 3 | 443 | 499 | 3,904 | 505 | 2,784 |
| 4 | 457 | 527 | 4,809 | 501 | 2,829 |
| 8 | 458 | 599 | 8,539 | 521 | 4,226 |
| 16 | 500 | 683 | 19,511 | 556 | 5,634 |

- On the slow link the extra CPU at 16 workers is 889 ms, of which the 50 µs sleep causes about 600. The remainder is not attributed. Candidates are the 2 ms poll of each worker's own event loop, and more event loops for the same bytes.
- At 16 workers the same scan sends 26 more requests on the slow link. `queue_units` splits row groups when there are fewer units than workers, each part reads its dictionaries again, and late requests are hedged. We didn't separate the two.
- With three cores, more workers cost CPU but at most 13% of elapsed time. **These runs don't show how the scheduler behaves on many real cores**, where 16 workers contend for one mutex per scan in parallel instead of taking turns. The simulated link also divides its bandwidth ideally among connections.
- The effect scales with elapsed time spent waiting, so slower links and longer scans waste more.

## iceblood today

- `run_plans` starts `pool.workers()` tasks, whatever the scan's size. Each has an event loop with `max_conns / workers` slots, its own TLS connections and its own poller.
- A worker steps over all concurrent scans. Units that landed go into the scan's shared state, so any worker can decode them. Only the owner drives the sockets.
- Without a runnable job, a worker with requests in flight waits up to 2 ms in its own poller. One without sleeps 50 µs. Neither is woken when another worker lands or queues a unit.
- One mutex guards each scan's state (`landed`, `ready`, `put_off`, footers, memory). Every step takes it, idle ones too.
- Admission is by bytes, and a unit is admitted whenever the scan is below its budget. `sched_model_tests.blood` checks that workers under these rules don't wait for each other forever.
- Assignment is dynamic: a slower core pulls fewer units.

## 1. Blocking idle workers

- **DuckDB** (source): a counting semaphore per pool. Scheduling *n* tasks signals *n* times. A task that waits for I/O returns `TASK_BLOCKED`, leaves the queue, and is queued again by the callback of the last read. Safeguard: `ScanReadAhead::TryPark` checks for completion under the lock that the completion takes, so the wake-up can't be lost.
- **ClickHouse** (source): idle threads wait on a condition variable each and form a LIFO stack, so that the thread that ran last, with the warmest cache, runs next. A woken thread wakes one more if tasks are left, which avoids waking all at once. File descriptors with pending reads sit in a `PollingQueue`, and tasks that become ready there run before others.
- **StarRocks** (source): blocked drivers go to a poller thread that spins over them with `pause` and `sched_yield`. An event scheduler replaces it when enabled. This is the design to avoid: it is our idle loop on a dedicated thread.
- **Umbra** (authors, [Wagner et al., SIGMOD 2021](https://db.cit.tum.de/~kohn/papers/query-scheduling-sigmod21.pdf)): workers never block, because the paper assumes data in memory. Its scheduler can't be copied for remote scans without this part.

**For iceblood.** A worker without requests waits on `std.sync.Semaphore`; whoever pushes to `landed`, `ready`, `waiting` or `put_off`, or frees memory, releases one permit per runnable unit. Finishing, failing and cancelling release all. A worker blocked in its poller needs a file descriptor to be woken by (eventfd on Linux, `EVFILT_USER` on macOS, a completion packet on Windows). Technique 3 makes that second case disappear. The model in `sched_model_tests.blood` should cover lost wake-ups before this is merged.

## 2. Worker count per scan

- **ClickHouse** (source): with `concurrent_threads_lazy_allocation` a query starts with one CPU slot and takes another only for pushed tasks that no idle thread covers. It stops adding when too many are idle. A single-row lookup never starts a second thread.
- **Trino** (source): `SplitConcurrencyController` samples every 100 ms and raises a task's splits by one while CPU utilisation is below 0.5, and lowers it when a split ends above that. When a leaf split blocks on its source and runnable splits don't fill the slots, more splits are admitted. Safeguards: at most a quarter of the pool's free memory a round, a quarter of the query's limit kept free, and no admission for tasks that wait for memory or for their output.
- **StarRocks** (source): I/O tasks per scan operator adapt every 50 ms, by one. A task added must raise scan speed by at least (n+5)/(n+4), or it is taken back.
- **Velox** (source, off by default): a scan starts with one driver and adds one after all running drivers have reported their memory, while the projected total stays under 0.7 of the query's capacity. It guards memory, not CPU.
- **DuckDB** (source): the maximum is static, the row-group count for one file and all threads for several. Tasks that can't run are parked, so excess threads cost nothing.

**For iceblood.** Start one worker, and add one when units that have landed exceed the workers that are idle, up to the cores. ClickHouse's rule fits better than a controller that samples: arrival of bytes is an exact signal and needs no interval. Because the first payload often lands in one burst, a landing of *n* units should wake or start *n* workers, not one per interval. Parts per row group (`queue_units`) then follow the workers that are running.

## 3. Receiving apart from decoding

- **DuckDB 2.0** (source): a REGULAR pool with one thread a core and an ASYNC pool of min(4 × threads, 256) that only does blocking reads. REGULAR threads take ASYNC tasks when they have none of their own. Authors ([July 2026](https://duckdb.org/2026/07/31/asynchronous-io.html)): TPC-H Q6 SF100 on S3 from 8.2 to 2.8 s against v1.5.5, on 64 vCPUs and 25 Gbit/s. A blocking thread per request needs no event loop, but costs up to 256 stacks and context switches.
- **ClickHouse** (source): Parquet reading has separate runners for I/O and for parsing. Each stage (footer, indexes, filter columns, others) has a share of the memory budget with a low mark, under which it always schedules, and a high mark. Safeguard: the first row group is privileged, so that a full budget can't deadlock.
- **AnyBlob** (authors, [Durner et al., VLDB 2023](https://vldb.org/pvldb/vol16/p2769-durner.pdf)): asynchronous sockets, many requests a thread. Any worker can be a retriever, a preparer or a processor; the scheduler moves workers between those roles. HTTPS takes over twice the CPU of HTTP. Up to 40% faster than the asynchronous AWS client on queries that compute a lot.
- **DataFusion** (source): a file opener is a state machine that returns CPU work, an I/O future or a decodable morsel, and idle siblings steal unopened files. Its documentation recommends, but doesn't enforce, a separate runtime for I/O. One outstanding I/O per stream.
- **Umbra with coroutines** (authors, [von Merzljak et al.](https://db.in.tum.de/~fent/papers/coroutines.pdf)): each thread polls its own ring only when it has no ready coroutine. That is our structure, for NVMe reads. A depth of 64 a thread was needed, and the gain vanished at 64 threads and above.

**For iceblood.** Per-worker loops share nothing, which is also what the [io_uring study](https://maxnilz.com/papers/io_uring%20for%20High-Performance%20DBMSs:%20When%20and%20How%20to%20Use%20It.pdf) recommends (authors), and TLS decryption stays on the core that decodes. Their costs: a socket is unattended for the whole decode of a unit, connections scale with workers, and idle workers have two things to wait for. The alternative is a few retriever loops, one to begin with, that receive and decrypt and hand units to workers through the semaphore. A second retriever starts when the first is busy all the time. Workers without decodable work take the retriever role, as in AnyBlob, so no core is reserved. Decryption on another core than the decoder costs a cache transfer, and we have no measurement of either side. **Build this only after a trial**: compare bytes received per second while all workers decode, with one retriever and without, on a link above 1 GB/s.

**Trial (24 December 2026): not built.** If unattended sockets cost time, small receive buffers have to make it worse. `tests/remote/receive_buffers.py` runs TPC-H SF10 over HTTPS from `s3sim` with three workers and buffers of 256 KB to 32 MB; medians of three runs on the client link and five near the store.

| Link | Query | 256 KB | 1 MB | 6 MB | 32 MB |
|---|---|---|---|---|---|
| 40 ms, 88 MB/s | Q1, 431 MB | 5,151 ms | 5,138 ms | 5,153 ms | 5,214 ms |
| 40 ms, 88 MB/s | Q6, 389 MB | 4,678 ms | 4,664 ms | 4,652 ms | 4,668 ms |
| 2 ms, 700 MB/s | Q1 | 1,008 ms | 1,032 ms | 1,028 ms | 989 ms |
| 2 ms, 700 MB/s | Q6 | 822 ms | 805 ms | 785 ms | 821 ms |

On the client link both queries take their transfer time (4,897 and 4,423 ms) and five to six round trips, so no way of receiving can save more than that remainder. Near the store the differences are within the variation between runs. Not covered: more than three workers, and links above 700 MB/s with TLS (nginx in front of `s3sim` is the limit there). Repeat it on a machine with 16 cores or more before ruling it out for those.

## 4. CPU slots between queries

- **ClickHouse** (source): `ConcurrencyControl` gives out 2 slots a core over all queries, with max-min fairness by default. With `use_concurrency_control_for_max_threads`, a query whose `max_threads` is automatic plans for slots / (running pipelines + 1) threads, at least one. That is read once, at the start. `cpu_slot_parking` returns the slot while a thread blocks on something other than CPU. Nested executors on a thread that already holds a slot aren't counted, or a query could wait for itself.
- **Trino** (source): `FairScheduler` has slots for twice the processors and a quantum of one second. Blocked splits hold none.
- **HyPer** (authors, [Leis et al., SIGMOD 2014](https://db.in.tum.de/~leis/papers/morsels.pdf)): parallelism changes at morsel boundaries. With one unrelated thread on the machine, static division lost 36.8% and morsels 4.7%.

**For iceblood.** Each server query runs in an engine process of its own, so a static share is all that a start-up option can give, and the operating system arbitrates the rest. A slot counter in shared memory, taken per unit and returned before blocking, would give ClickHouse's behaviour across processes. Safeguards needed: every query keeps one slot whatever the others hold, and slots of a process that died are reclaimed. Techniques 1 and 2 come first, since idle workers must not hold slots.

## 5. Balancing retrieval with processing

- **AnyBlob** (authors, section 4.3): required bandwidth = min(bandwidth, bandwidth × processing speed / retrieval speed), and retrievers in the same proportion. Requests = throughput × (base latency + size × data latency) / size, about 200 to 250 for 100 Gbit/s on S3 with 8 to 16 MiB each.
- **StarRocks** (source): lowers I/O tasks when the source outruns the operator, and adds tasks without the speed test only when the operator could take four times as much. Slow storage keeps a floor, a quarter of the maximum from 50 ms/MB and half from 100 ms/MB, so that latency isn't mistaken for a slow consumer.
- **DuckDB** (source): bounds read-ahead by memory only: 8 to 64 MB a thread, at most an eighth of the limit, always one job admitted. When less than 8 MB is granted, it reads nothing ahead. See [memory](memory.md).

**For iceblood.** Bytes in flight and landed are bounded by the scan's budget, so a CPU-bound scan stops asking once that is full. What is lost until then is memory and, with a LIMIT or a tightening bar, needless requests.

## 6. Morsel size

- **HyPer** (authors): overhead is negligible above 10,000 tuples; the default is about 100,000.
- **Umbra** (authors): a target of 2 ms per morsel, from a running estimate of throughput. Fixed morsels of 60,000 tuples varied over 30-fold in duration. When the predicted rest of a pipeline falls below workers × 2 ms, morsels shrink so that all workers end together.
- **iceblood**: a unit is a row group or a part of one, split evenly when units are scarce (R12). There is no shrinking toward the end. Local scans gain most, since remote parts can't be smaller than a sensible request.

## 7. Time slices and priorities

- **Umbra** (authors): stride scheduling with thread-local state and priorities that decay with consumed CPU time. 128 active queries at most. Scheduling costs about 0.05%. Short queries at full load: 4.5 times lower latency in the geometric mean than the previous Umbra. The assumption that workers never block applies here too.
- **StarRocks** (source): eight queue levels by consumed time, with a slice of 200 ms at the lowest and a ratio of 1.2 between levels. A level that was empty for long is caught up, so that it can't monopolise the pool.
- **Trino** (source): the older time-sharing executor has levels at 0, 1, 10, 60 and 300 seconds of consumed time.
- **DuckDB** (source): `scheduler_process_partial`, off by default, makes long tasks yield.
- **iceblood**: the operating system's scheduler does this between engine processes. It becomes necessary only if queries come to share one process.

## 8. Affinity, NUMA and pinning

- **HyPer** (authors): NUMA-local morsels gave 1.57 times (Nehalem EX) and 2.40 times (Sandy Bridge EP) over the operating system's placement in the geometric mean of TPC-H, in memory. Thieves take from the nearest socket first.
- **DuckDB main, not in 2.0.1** (source): `ScanAffinityQueue` puts each job on the shard of the threads that hold most of its cached bytes. Thieves visit shards by XOR distance. Safeguards: a window of 256 jobs, so that order stays roughly that of the scan, and an authoritative pass over all shards before a thread concludes that there is no work.
- **DuckDB pinning** (source): `pin_threads` is automatic, on Linux with glibc only, from 64 threads on, only if the affinity mask has enough CPUs, and never for ASYNC threads.
- **P and E cores.** [Schuhknecht and Islam, BTW 2023](https://dl.gi.de/bitstream/handle/20.500.12116/40352/C1-2.pdf) (authors, i9-12900K): sequential scans run almost alike on both kinds, sorts and random access don't. Assignment that knows the core type helped mixed batches with updates; for read-heavy ones a plain uniform push was sometimes as good. No engine above treats E cores specially. iceblood's pull-based assignment is adequate; anything that divides work evenly by worker is not, which makes shrinking units (6) worth more there.

## io_uring

The [study by Jasny et al.](https://maxnilz.com/papers/io_uring%20for%20High-Performance%20DBMSs:%20When%20and%20How%20to%20Use%20It.pdf) (authors) measured 1.10 times over epoll as a drop-in for a shuffle at 400 Gbit/s, and up to 2.5 times with zero-copy and a redesign. Zero-copy receive hands ciphertext to the application, so TLS in user space still copies while decrypting. ClickHouse's settings advise against its io_uring reader for local files (source), and DuckDB is only evaluating it (authors). Set aside.

## Order of work

1. Semaphore for workers without requests; extend the scheduler's model test to lost wake-ups.
2. One worker at the start, growth by landed units.
3. Repeat the tables above on a machine with 16 or more cores and a real bucket. Decide on retrievers (3) and on splitting the scan's mutex from those numbers.
4. Slots across engine processes, with a benchmark of concurrent streams that reports p50 and p99.

## Limits

- One query shape, 3 cores, simulated storage. Nothing here was measured on S3 or on more cores.
- Only iceblood was run. No other engine's scheduler was timed.
- Photon, Snowflake and BigQuery are closed source and not covered.
- "Performance or Efficiency? A Tale of Two Cores for DB Workloads" (Sen, DaMoN 2024) is relevant to P and E cores, but we had no access to its text.
