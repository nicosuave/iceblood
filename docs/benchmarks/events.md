# Event query shapes

Cold latency, CPU time and peak RSS of iceblood and DuckDB 2.0.1 on query shapes common in product analytics, over synthetic Iceberg tables behind a REST catalog.
Tables, queries and reproduction: [tests/events](../../tests/events/README.md).

## 1-2 ms TTFB, 1,250 MB/s

Median of three runs, iceblood / DuckDB. Speedup is DuckDB's latency over iceblood's.

Versions: iceblood a0833b5f, DuckDB 2.0.1 · [Methodology](methodology.md#event-queries)

| Query | Latency, ms | Speedup | CPU, ms | Peak RSS, MB | Requests | MB |
|---|---:|---:|---:|---:|---:|---:|
| `constants_cte` | 222 / 1,854 | 8.35x | 323 / 2,001 | 91 / 687 | 50 / 47 | 22.5 / 31.0 |
| `correlated_empty` | 101 / 385 | 3.81x | 87 / 693 | 57 / 313 | 7 / 261 | 8.1 / 102.8 |
| `correlated_few` | 1,395 / 1,327 | **0.95x** | 3,765 / 3,571 | 746 / 645 | 278 / 493 | 117.9 / 200.5 |
| `count_deletes` | 299 / 582 | 1.95x | 652 / 1,457 | 74 / 140 | 70 / 25 | 19.4 / 19.6 |
| `distinct_union` | 248 / 2,210 | 8.91x | 391 / 2,547 | 98 / 794 | 85 / 32 | 24.5 / 46.9 |
| `distinct_wide` | 1,014 / 2,562 | 2.53x | 2,327 / 3,668 | 496 / 1,386 | 149 / 90 | 134.3 / 166.5 |
| `distinct_wide`, 64 threads | 1,106 / 2,841 | 2.57x | 2,859 / 3,808 | 866 / 1,398 | 150 / 90 | 135.3 / 166.5 |
| `json_carried` | 380 / 475 | 1.25x | 632 / 1,017 | 199 / 403 | 81 / 59 | 58.5 / 64.0 |
| `nine_ranges` | 3,009 / 5,711 | 1.90x | 8,061 / 16,538 | 819 / 859 | 318 / 391 | 167.5 / 165.3 |
| `one_hour` | 246 / 2,338 | 9.50x | 386 / 4,521 | 94 / 657 | 44 / 37 | 26.4 / 30.0 |
| `small_table` | 61 / 98 | 1.61x | 48 / 87 | 38 / 99 | 5 / 5 | 4.1 / 4.1 |
| `text_functions` | 291 / 1,989 | 6.84x | 421 / 4,000 | 120 / 756 | 68 / 106 | 33.1 / 53.2 |

## 40 ms TTFB, 88 MB/s

Median of three runs, iceblood / DuckDB. Speedup is DuckDB's latency over iceblood's.

Versions: iceblood a0833b5f, DuckDB 2.0.1 · [Methodology](methodology.md#event-queries)

| Query | Latency, ms | Speedup | CPU, ms | Peak RSS, MB | Requests | MB |
|---|---:|---:|---:|---:|---:|---:|
| `constants_cte` | 714 / 2,483 | 3.48x | 414 / 3,710 | 95 / 683 | 50 / 47 | 22.6 / 31.0 |
| `correlated_empty` | 331 / 1,686 | 5.09x | 94 / 1,280 | 56 / 293 | 7 / 274 | 8.1 / 103.0 |
| `correlated_few` | 2,463 / 3,037 | 1.23x | 3,838 / 4,359 | 797 / 587 | 341 / 493 | 137.2 / 200.5 |
| `count_deletes` | 623 / 995 | 1.60x | 781 / 1,658 | 77 / 140 | 55 / 25 | 19.2 / 19.6 |
| `distinct_union` | 727 / 2,873 | 3.95x | 433 / 2,681 | 98 / 760 | 89 / 32 | 26.2 / 46.9 |
| `distinct_wide` | 2,168 / 4,409 | 2.03x | 2,340 / 3,822 | 488 / 1,284 | 72 / 90 | 135.2 / 166.5 |
| `distinct_wide`, 64 threads | 2,161 / 4,313 | 2.00x | 3,151 / 3,654 | 841 / 1,381 | 101 / 90 | 147.0 / 166.5 |
| `json_carried` | 1,187 / 1,274 | 1.07x | 686 / 1,011 | 213 / 375 | 53 / 59 | 60.4 / 64.0 |
| `nine_ranges` | 4,276 / 5,386 | 1.26x | 7,897 / 14,147 | 809 / 867 | 292 / 391 | 191.0 / 165.3 |
| `one_hour` | 766 / 2,550 | 3.33x | 389 / 2,393 | 96 / 659 | 46 / 37 | 28.1 / 30.0 |
| `small_table` | 292 / 321 | 1.10x | 53 / 83 | 38 / 99 | 5 / 5 | 4.1 / 4.1 |
| `text_functions` | 860 / 3,084 | 3.59x | 459 / 4,893 | 116 / 734 | 69 / 106 | 36.1 / 53.2 |

## Slower than DuckDB

- **`correlated_few` at 1-2 ms TTFB**: 0.95x, within noise (1.13x in an earlier run on slightly smaller tables). The aggregates read only 59% of DuckDB's bytes; the remaining cost is CPU time
  and peak RSS, which is higher than DuckDB's on both links.

## Changes since 8aa44f54

Latency in ms of both builds in the same run, near / far:

| Query | 8aa44f54 | a0833b5f | Main cause |
|---|---:|---:|---|
| `correlated_empty` | 4,398 / 4,409 | 101 / 331 | Correlated subqueries aggregate only rows that match the outer keys (#438) |
| `correlated_few` | 4,072 / 4,300 | 1,395 / 2,463 | As above |
| `constants_cte` | 549 / 1,169 | 222 / 714 | One-row CTE constants folded before planning (#432), independent aggregates scanned in one round (#417) |
| `json_carried` | 569 / 1,652 | 380 / 1,187 | One scan for both sides of a `UNION` (#441) |

## Methodology

| Parameter | Value |
|---|---|
| Build | iceblood a0833b5f, DuckDB 2.0.1, 2026-12-24 |
| Host | 4 cores; engine pinned to 3, store and TLS termination on the fourth |
| Threads | iceblood 3, DuckDB 12, except where stated |
| Object store | Simulated S3 over HTTPS; TCP and TLS handshakes are not delayed. TLS termination limits throughput to about 750 MB/s |
| Tables | 5,000 snapshots each; `events` has 365 day partitions, a manifest of 12 MB and files of 485 MB |

- iceblood's latency and CPU time are the whole process's. DuckDB's are those of `ATTACH` and the query, without process startup and extension loading.
- Both engines return the same results for every query.
