# TPC-H SF10: file layouts

TPC-H over Snappy-compressed, dictionary-fallback and skewed variants of the `plain` layout, 2026-12-24.

## Results

| Layout | Difference from `plain` |
|---|---|
| `snappy` | Snappy instead of Zstd |
| `fallback` | Column chunks exceed the dictionary size limit and fall back to PLAIN encoding |
| `skewed` | Heavy hitters: ten customers hold 40% of orders and ten parts 40% of lineitems |

Geometric mean time per query (lower is better). iceblood is faster on all 22 queries of every layout:

Versions: iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: bars of Cold, Warm by Layout -->

| Layout | Engine | Cold | Warm |
|---|---|---:|---:|
| `snappy` | **iceblood ed2da3db** | **1,147 ms** | **466 ms** |
| `snappy` | DuckDB 2.0.1 | 1,785 ms (iceblood 1.6x faster) | 1,057 ms (iceblood 2.3x faster) |
| `snappy` | ClickHouse 26.12.4.14 | 3,377 ms (iceblood 2.9x faster) | 1,107 ms (iceblood 2.4x faster) |
| `fallback` | **iceblood ed2da3db** | **1,108 ms** | **287 ms** |
| `fallback` | DuckDB 2.0.1 | 1,817 ms (iceblood 1.6x faster) | 1,282 ms (iceblood 4.5x faster) |
| `fallback` | ClickHouse 26.12.4.14 | 3,136 ms (iceblood 2.8x faster) | 1,343 ms (iceblood 4.7x faster) |
| `skewed` | **iceblood ed2da3db** | **1,008 ms** | **269 ms** |
| `skewed` | DuckDB 2.0.1 | 1,812 ms (iceblood 1.8x faster) | 1,253 ms (iceblood 4.7x faster) |
| `skewed` | ClickHouse 26.12.4.14 | 3,025 ms (iceblood 3.0x faster) | 1,314 ms (iceblood 4.9x faster) |

- **Regressions**: none.
- **Smallest margins**: Q6 cold vs. DuckDB on `snappy` (1.13x), Q14 cold vs. DuckDB on `fallback` (1.19x), Q6 cold vs. DuckDB on `skewed` (1.25x), Q14 warm vs. ClickHouse on `fallback` (1.42x).
- **Warm**: iceblood's data cache also keeps decompressed Parquet pages, see [TPC-H SF10](tpch-sf10.md). It does so for Zstd and gzip only, so `snappy` pages are
  decompressed on every run and the warm speedup is about half that of the other layouts.
- **Correctness**: all iceblood results match. ClickHouse Q8 differs on every layout (decimal division limited to scale 4).

## Setup

| Parameter | Value |
|---|---|
| Host | 4 cores, 16 GB; engine pinned to 3 cores, `s3sim` and nginx (TLS 1.3) on the fourth |
| Object store | Simulated S3 over HTTPS: 20 ms TTFB, 100 MB/s per connection, 600 MB/s aggregate |
| Versions | iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 |
| Threads | iceblood 3, DuckDB and ClickHouse 12 |
| Data cache | iceblood and ClickHouse 4,000 MB; DuckDB default `memory_limit` (80% of RAM). No query's working set exceeds these |
| Runs per query | 2 cold processes, 2 warm runs; median reported (lower of two) |

- Cold latency excludes DuckDB's and ClickHouse's `CREATE VIEW`/`CREATE TABLE` (**Opening**), which already fetch table metadata. This favors both.
- Differences under 10% are within noise.
- DuckDB is closer, and at SF1 faster, when scanning the Parquet files directly with metadata caching enabled: see [DuckDB scan configurations](conditions.md).
- Metric definitions and simulator limitations: [apps/bench](../../apps/bench/README.md). Reproduction: [tests/benchmark](../../tests/benchmark/README.md).

## snappy

Versions: iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1145 | 0 | 1145-1223 | 572 | 572-815 | 1157 | 223 | 540 | 0 | 0 | matches |
| Q1 | duckdb | 1382 | 93 | 1382-1708 | 940 | 940-1075 | 1754 | 323 | 532 | 3 | 0 | matches |
| Q1 | clickhouse | 3299 | 127 | 3299-3428 | 1828 | 1828-1967 | 3537 | 83 | 650 | 1 | 0 | matches |
| Q2 | iceblood | 413 | 0 | 413-414 | 126 | 126-142 | 427 | 111 | 76 | 16 | 0 | matches |
| Q2 | duckdb | 1137 | 450 | 1137-1152 | 645 | 645-680 | 1854 | 117 | 75 | 19 | 0 | matches |
| Q2 | clickhouse | 1429 | 586 | 1429-1447 | 455 | 455-495 | 2116 | 68 | 107 | 9 | 0 | matches |
| Q3 | iceblood | 1561 | 0 | 1561-1570 | 738 | 738-782 | 1577 | 561 | 720 | 0 | 0 | matches |
| Q3 | duckdb | 1992 | 272 | 1992-2011 | 1145 | 1145-1234 | 2574 | 458 | 693 | 9 | 0 | matches |
| Q3 | clickhouse | 4553 | 354 | 4553-4625 | 1202 | 1202-1213 | 5031 | 213 | 997 | 3 | 0 | matches |
| Q4 | iceblood | 847 | 0 | 847-854 | 350 | 350-437 | 860 | 326 | 372 | 0 | 0 | matches |
| Q4 | duckdb | 1184 | 183 | 1184-1191 | 766 | 766-783 | 1659 | 262 | 368 | 6 | 0 | matches |
| Q4 | clickhouse | 2897 | 243 | 2897-3021 | 662 | 662-697 | 3270 | 185 | 569 | 2 | 0 | matches |
| Q5 | iceblood | 1760 | 0 | 1760-1780 | 683 | 683-751 | 1776 | 578 | 783 | 5 | 8 | matches |
| Q5 | duckdb | 2464 | 537 | 2464-2497 | 1366 | 1366-1427 | 3285 | 535 | 758 | 18 | 0 | matches |
| Q5 | clickhouse | 4869 | 695 | 4869-4906 | 1133 | 1133-1147 | 5698 | 241 | 1010 | 6 | 0 | matches |
| Q6 | iceblood | 924 | 0 | 924-926 | 246 | 246-256 | 935 | 226 | 508 | 6 | 5 | matches |
| Q6 | duckdb | 1048 | 93 | 1048-1065 | 404 | 404-412 | 1433 | 323 | 480 | 3 | 0 | matches |
| Q6 | clickhouse | 2469 | 124 | 2469-2534 | 528 | 528-548 | 2732 | 83 | 650 | 1 | 0 | matches |
| Q7 | iceblood | 1780 | 0 | 1780-1836 | 795 | 795-802 | 1796 | 568 | 858 | 0 | 0 | matches |
| Q7 | duckdb | 2458 | 444 | 2458-2490 | 1543 | 1543-1682 | 3179 | 571 | 826 | 16 | 0 | matches |
| Q7 | clickhouse | 5343 | 584 | 5343-5460 | 1465 | 1465-1562 | 6091 | 218 | 1118 | 6 | 0 | matches |
| Q8 | iceblood | 2253 | 0 | 2253-2276 | 880 | 880-923 | 2272 | 712 | 1143 | 59 | 0 | matches |
| Q8 | duckdb | 3105 | 625 | 3105-3219 | 1610 | 1610-1719 | 4021 | 678 | 1066 | 22 | 0 | matches |
| Q8 | clickhouse | 5673 | 811 | 5673-5786 | 1392 | 1392-1435 | 6647 | 302 | 1278 | 8 | 0 | row 2 column 2 is 0.0394, not 0.03948968749183992 |
| Q9 | iceblood | 2696 | 0 | 2696-2727 | 1503 | 1503-1514 | 2714 | 1052 | 1168 | 0 | 1 | matches |
| Q9 | duckdb | 4109 | 533 | 4109-4401 | 2952 | 2952-3083 | 4934 | 722 | 1110 | 18 | 0 | matches |
| Q9 | clickhouse | 6687 | 699 | 6687-6754 | 2188 | 2188-2401 | 7552 | 298 | 1294 | 6 | 0 | matches |
| Q10 | iceblood | 1641 | 0 | 1641-1643 | 753 | 753-833 | 1657 | 563 | 680 | 16 | 2 | matches |
| Q10 | duckdb | 2543 | 362 | 2543-2590 | 1518 | 1518-1634 | 3187 | 536 | 733 | 12 | 0 | matches |
| Q10 | clickhouse | 5185 | 472 | 5185-5189 | 1813 | 1813-2132 | 5804 | 218 | 948 | 4 | 0 | matches |
| Q11 | iceblood | 322 | 0 | 322-330 | 98 | 98-104 | 336 | 70 | 70 | 4 | 0 | matches |
| Q11 | duckdb | 878 | 270 | 878-878 | 473 | 473-485 | 1434 | 77 | 70 | 12 | 0 | matches |
| Q11 | clickhouse | 1001 | 355 | 1001-1025 | 402 | 402-646 | 1488 | 49 | 84 | 6 | 0 | matches |
| Q12 | iceblood | 1071 | 0 | 1071-1073 | 435 | 435-465 | 1089 | 386 | 475 | 0 | 0 | matches |
| Q12 | duckdb | 1344 | 182 | 1344-1348 | 681 | 681-818 | 1799 | 411 | 460 | 6 | 0 | matches |
| Q12 | clickhouse | 3316 | 238 | 3316-3337 | 1341 | 1341-1438 | 3693 | 185 | 675 | 2 | 0 | matches |
| Q13 | iceblood | 1300 | 0 | 1300-1316 | 938 | 938-954 | 1316 | 209 | 448 | 16 | 0 | matches |
| Q13 | duckdb | 2834 | 182 | 2834-2842 | 2377 | 2377-2435 | 3306 | 252 | 435 | 6 | 0 | matches |
| Q13 | clickhouse | 2701 | 237 | 2701-2709 | 1476 | 1476-1520 | 3079 | 97 | 452 | 2 | 0 | matches |
| Q14 | iceblood | 1498 | 0 | 1498-1510 | 457 | 457-469 | 1513 | 395 | 800 | 0 | 0 | matches |
| Q14 | duckdb | 1784 | 183 | 1784-1826 | 886 | 886-955 | 2266 | 463 | 743 | 6 | 0 | matches |
| Q14 | clickhouse | 4269 | 241 | 4269-4358 | 819 | 819-871 | 4661 | 157 | 1107 | 2 | 0 | matches |
| Q15 | iceblood | 1188 | 0 | 1188-1210 | 358 | 358-365 | 1204 | 289 | 598 | 10 | 12 | matches |
| Q15 | duckdb | 1383 | 184 | 1383-1396 | 705 | 705-708 | 1873 | 397 | 595 | 6 | 0 | matches |
| Q15 | clickhouse | 3690 | 237 | 3690-3753 | 1398 | 1398-1481 | 4094 | 94 | 785 | 3 | 0 | matches |
| Q16 | iceblood | 352 | 0 | 352-358 | 154 | 154-174 | 382 | 66 | 51 | 12 | 0 | matches |
| Q16 | duckdb | 926 | 362 | 926-1013 | 608 | 608-661 | 1568 | 75 | 50 | 9 | 0 | matches |
| Q16 | clickhouse | 1088 | 473 | 1088-1089 | 465 | 465-502 | 1687 | 50 | 69 | 3 | 0 | matches |
| Q17 | iceblood | 1300 | 0 | 1300-1361 | 428 | 428-480 | 1313 | 372 | 711 | 2 | 0 | matches |
| Q17 | duckdb | 1958 | 184 | 1958-1989 | 1046 | 1046-1060 | 2439 | 410 | 668 | 7 | 0 | matches |
| Q17 | clickhouse | 4372 | 241 | 4372-4431 | 1515 | 1515-1518 | 4777 | 219 | 861 | 3 | 0 | matches |
| Q18 | iceblood | 1513 | 0 | 1513-1545 | 927 | 927-982 | 1548 | 428 | 403 | 10 | 0 | matches |
| Q18 | duckdb | 2656 | 270 | 2656-2827 | 2092 | 2092-2119 | 3211 | 311 | 398 | 10 | 0 | matches |
| Q18 | clickhouse | 3924 | 357 | 3924-4213 | 1956 | 1956-2159 | 4449 | 186 | 600 | 4 | 0 | matches |
| Q19 | iceblood | 1421 | 0 | 1421-1434 | 466 | 466-544 | 1446 | 511 | 762 | 0 | 16 | matches |
| Q19 | duckdb | 1783 | 181 | 1783-1826 | 908 | 908-912 | 2272 | 559 | 738 | 6 | 0 | matches |
| Q19 | clickhouse | 4359 | 238 | 4359-4437 | 1341 | 1341-1473 | 4743 | 158 | 1033 | 2 | 0 | matches |
| Q20 | iceblood | 1534 | 0 | 1534-1560 | 415 | 415-449 | 1548 | 500 | 725 | 2 | 0 | matches |
| Q20 | duckdb | 2102 | 448 | 2102-2111 | 1074 | 1074-1178 | 2839 | 469 | 681 | 15 | 0 | matches |
| Q20 | clickhouse | 4605 | 578 | 4605-4732 | 1044 | 1044-1086 | 5341 | 256 | 879 | 5 | 0 | matches |
| Q21 | iceblood | 2028 | 0 | 2028-2086 | 1414 | 1414-1530 | 2043 | 365 | 524 | 5 | 0 | matches |
| Q21 | duckdb | 3359 | 359 | 3359-3525 | 2910 | 2910-3069 | 4005 | 406 | 500 | 14 | 0 | matches |
| Q21 | clickhouse | 6477 | 465 | 6477-6520 | 3253 | 3253-3328 | 7110 | 266 | 742 | 6 | 0 | matches |
| Q22 | iceblood | 467 | 0 | 467-494 | 190 | 190-220 | 476 | 88 | 108 | 4 | 0 | matches |
| Q22 | duckdb | 895 | 180 | 895-926 | 576 | 576-582 | 1358 | 86 | 106 | 7 | 0 | matches |
| Q22 | clickhouse | 1577 | 240 | 1577-1586 | 513 | 513-552 | 1953 | 56 | 188 | 3 | 0 | matches |

## fallback

Versions: iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1138 | 0 | 1138-1225 | 719 | 719-972 | 1151 | 170 | 418 | 0 | 0 | matches |
| Q1 | duckdb | 1658 | 93 | 1658-1911 | 1481 | 1481-1581 | 2051 | 258 | 408 | 3 | 0 | matches |
| Q1 | clickhouse | 3085 | 128 | 3085-3102 | 2197 | 2197-2242 | 3363 | 78 | 483 | 1 | 0 | matches |
| Q2 | iceblood | 495 | 0 | 495-499 | 76 | 76-113 | 512 | 107 | 45 | 9 | 0 | matches |
| Q2 | duckdb | 1197 | 451 | 1197-1264 | 774 | 774-817 | 1942 | 94 | 45 | 19 | 0 | matches |
| Q2 | clickhouse | 1547 | 587 | 1547-1589 | 655 | 655-674 | 2260 | 66 | 85 | 9 | 0 | matches |
| Q3 | iceblood | 1384 | 0 | 1384-1432 | 338 | 338-866 | 1401 | 411 | 441 | 10 | 0 | matches |
| Q3 | duckdb | 1803 | 271 | 1803-1914 | 1325 | 1325-1404 | 2346 | 360 | 432 | 9 | 0 | matches |
| Q3 | clickhouse | 4117 | 355 | 4117-4261 | 1501 | 1501-1556 | 4624 | 177 | 746 | 3 | 0 | matches |
| Q4 | iceblood | 837 | 0 | 837-871 | 214 | 214-309 | 854 | 331 | 246 | 0 | 0 | matches |
| Q4 | duckdb | 1119 | 183 | 1119-1158 | 787 | 787-842 | 1603 | 241 | 247 | 6 | 0 | matches |
| Q4 | clickhouse | 2470 | 242 | 2470-2482 | 754 | 754-776 | 2848 | 179 | 424 | 2 | 0 | matches |
| Q5 | iceblood | 2047 | 0 | 2047-2135 | 366 | 366-869 | 2074 | 529 | 512 | 10 | 0 | matches |
| Q5 | duckdb | 2695 | 536 | 2695-2739 | 1869 | 1869-2108 | 3554 | 437 | 511 | 18 | 0 | matches |
| Q5 | clickhouse | 4724 | 704 | 4724-4770 | 1764 | 1764-1874 | 5609 | 145 | 935 | 6 | 0 | matches |
| Q6 | iceblood | 758 | 0 | 758-767 | 116 | 116-409 | 769 | 214 | 372 | 0 | 1 | matches |
| Q6 | duckdb | 928 | 95 | 928-942 | 531 | 531-627 | 1334 | 258 | 366 | 3 | 0 | matches |
| Q6 | clickhouse | 2198 | 124 | 2198-2243 | 704 | 704-735 | 2445 | 78 | 483 | 1 | 0 | matches |
| Q7 | iceblood | 2014 | 0 | 2014-2236 | 379 | 379-837 | 2038 | 580 | 578 | 0 | 0 | matches |
| Q7 | duckdb | 2755 | 448 | 2755-2825 | 1805 | 1805-1927 | 3528 | 473 | 579 | 16 | 0 | matches |
| Q7 | clickhouse | 4819 | 589 | 4819-5021 | 1801 | 1801-1980 | 5567 | 137 | 982 | 6 | 0 | matches |
| Q8 | iceblood | 2402 | 0 | 2402-2526 | 407 | 407-1334 | 2423 | 617 | 728 | 0 | 0 | matches |
| Q8 | duckdb | 3154 | 638 | 3154-3263 | 2372 | 2372-2421 | 4109 | 513 | 720 | 22 | 0 | matches |
| Q8 | clickhouse | 5080 | 812 | 5080-5654 | 1986 | 1986-2149 | 6060 | 161 | 947 | 8 | 0 | row 2 column 2 is 0.0394, not 0.03948968749183992 |
| Q9 | iceblood | 3281 | 0 | 3281-3292 | 907 | 907-1612 | 3311 | 748 | 772 | 24 | 0 | matches |
| Q9 | duckdb | 4490 | 536 | 4490-4654 | 3477 | 3477-3527 | 5373 | 558 | 763 | 18 | 0 | matches |
| Q9 | clickhouse | 5778 | 699 | 5778-5852 | 2994 | 2994-3187 | 6645 | 171 | 921 | 6 | 0 | matches |
| Q10 | iceblood | 1419 | 0 | 1419-1496 | 407 | 407-883 | 1443 | 500 | 368 | 17 | 1 | matches |
| Q10 | duckdb | 2430 | 359 | 2430-2585 | 1911 | 1911-2170 | 3112 | 391 | 430 | 12 | 0 | matches |
| Q10 | clickhouse | 4734 | 468 | 4734-4924 | 2161 | 2161-2171 | 5361 | 190 | 687 | 4 | 0 | matches |
| Q11 | iceblood | 462 | 0 | 462-477 | 88 | 88-97 | 481 | 95 | 53 | 0 | 0 | matches |
| Q11 | duckdb | 1025 | 271 | 1025-1052 | 658 | 658-741 | 1578 | 69 | 53 | 12 | 0 | matches |
| Q11 | clickhouse | 1120 | 355 | 1120-1135 | 599 | 599-847 | 1625 | 40 | 67 | 6 | 0 | matches |
| Q12 | iceblood | 970 | 0 | 970-1012 | 227 | 227-442 | 985 | 323 | 361 | 6 | 0 | matches |
| Q12 | duckdb | 1250 | 182 | 1250-1375 | 705 | 705-773 | 1700 | 360 | 337 | 6 | 0 | matches |
| Q12 | clickhouse | 2889 | 241 | 2889-2964 | 1490 | 1490-1567 | 3272 | 179 | 526 | 2 | 0 | matches |
| Q13 | iceblood | 1148 | 0 | 1148-1366 | 548 | 548-941 | 1164 | 130 | 268 | 7 | 0 | matches |
| Q13 | duckdb | 2817 | 180 | 2817-3292 | 2173 | 2173-2212 | 3303 | 174 | 268 | 6 | 0 | matches |
| Q13 | clickhouse | 2427 | 240 | 2427-2480 | 1487 | 1487-1692 | 2805 | 64 | 301 | 2 | 0 | matches |
| Q14 | iceblood | 1188 | 0 | 1188-1218 | 641 | 641-753 | 1201 | 305 | 544 | 0 | 0 | matches |
| Q14 | duckdb | 1417 | 180 | 1417-1663 | 1020 | 1020-1086 | 1869 | 335 | 531 | 6 | 0 | matches |
| Q14 | clickhouse | 3562 | 237 | 3562-3587 | 908 | 908-923 | 3934 | 93 | 875 | 2 | 0 | matches |
| Q15 | iceblood | 1056 | 0 | 1056-1098 | 694 | 694-723 | 1079 | 288 | 520 | 0 | 0 | matches |
| Q15 | duckdb | 1550 | 183 | 1550-1612 | 1005 | 1005-1077 | 2034 | 332 | 493 | 6 | 0 | matches |
| Q15 | clickhouse | 3927 | 238 | 3927-4240 | 1726 | 1726-1841 | 4309 | 89 | 676 | 3 | 0 | matches |
| Q16 | iceblood | 288 | 0 | 288-314 | 107 | 107-201 | 323 | 54 | 20 | 6 | 0 | matches |
| Q16 | duckdb | 847 | 359 | 847-876 | 604 | 604-606 | 1515 | 51 | 20 | 9 | 0 | matches |
| Q16 | clickhouse | 1037 | 468 | 1037-1152 | 446 | 446-474 | 1647 | 47 | 43 | 3 | 0 | matches |
| Q17 | iceblood | 1197 | 0 | 1197-1208 | 151 | 151-511 | 1214 | 248 | 478 | 13 | 0 | matches |
| Q17 | duckdb | 1848 | 183 | 1848-2175 | 1354 | 1354-1384 | 2314 | 279 | 460 | 7 | 0 | matches |
| Q17 | clickhouse | 4254 | 241 | 4254-4404 | 1830 | 1830-1974 | 4642 | 153 | 736 | 3 | 0 | matches |
| Q18 | iceblood | 1138 | 0 | 1138-1183 | 452 | 452-681 | 1162 | 625 | 164 | 20 | 1 | matches |
| Q18 | duckdb | 2742 | 270 | 2742-2768 | 2010 | 2010-2083 | 3327 | 613 | 193 | 10 | 0 | matches |
| Q18 | clickhouse | 3347 | 362 | 3347-3446 | 1739 | 1739-1920 | 3876 | 176 | 381 | 4 | 0 | matches |
| Q19 | iceblood | 1140 | 0 | 1140-1182 | 168 | 168-505 | 1161 | 658 | 500 | 0 | 0 | matches |
| Q19 | duckdb | 1856 | 184 | 1856-1869 | 1267 | 1267-1314 | 2340 | 397 | 526 | 6 | 0 | matches |
| Q19 | clickhouse | 3982 | 241 | 3982-4168 | 1566 | 1566-1641 | 4387 | 152 | 863 | 2 | 0 | matches |
| Q20 | iceblood | 1738 | 0 | 1738-1843 | 245 | 245-652 | 1761 | 442 | 570 | 15 | 1 | matches |
| Q20 | duckdb | 2250 | 447 | 2250-2310 | 1479 | 1479-1553 | 2993 | 390 | 568 | 15 | 0 | matches |
| Q20 | clickhouse | 4424 | 584 | 4424-4431 | 1297 | 1297-1508 | 5176 | 189 | 730 | 5 | 0 | matches |
| Q21 | iceblood | 1990 | 0 | 1990-1994 | 829 | 829-966 | 2009 | 277 | 395 | 5 | 0 | matches |
| Q21 | duckdb | 3841 | 356 | 3841-3966 | 3450 | 3450-3542 | 4468 | 385 | 391 | 14 | 0 | matches |
| Q21 | clickhouse | 6414 | 468 | 6414-6491 | 3835 | 3835-4366 | 7034 | 185 | 812 | 6 | 0 | matches |
| Q22 | iceblood | 422 | 0 | 422-446 | 105 | 105-205 | 434 | 66 | 70 | 3 | 0 | matches |
| Q22 | duckdb | 977 | 180 | 977-1002 | 639 | 639-642 | 1423 | 64 | 69 | 7 | 0 | matches |
| Q22 | clickhouse | 1348 | 240 | 1348-1361 | 611 | 611-617 | 1711 | 40 | 108 | 3 | 0 | matches |

## skewed

Versions: iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1001 | 0 | 1001-1248 | 587 | 587-950 | 1014 | 164 | 418 | 15 | 8 | matches |
| Q1 | duckdb | 1559 | 93 | 1559-1629 | 1191 | 1191-1678 | 1930 | 259 | 414 | 3 | 0 | matches |
| Q1 | clickhouse | 3089 | 125 | 3089-3254 | 2246 | 2246-2375 | 3348 | 78 | 514 | 1 | 0 | matches |
| Q2 | iceblood | 358 | 0 | 358-394 | 78 | 78-115 | 370 | 106 | 51 | 13 | 0 | matches |
| Q2 | duckdb | 1186 | 444 | 1186-1196 | 667 | 667-669 | 1881 | 105 | 50 | 19 | 0 | matches |
| Q2 | clickhouse | 1459 | 587 | 1459-1483 | 514 | 514-538 | 2182 | 67 | 87 | 9 | 0 | matches |
| Q3 | iceblood | 1368 | 0 | 1368-1534 | 347 | 347-951 | 1384 | 470 | 419 | 0 | 2 | matches |
| Q3 | duckdb | 2231 | 271 | 2231-2258 | 1502 | 1502-1655 | 2797 | 345 | 421 | 9 | 0 | matches |
| Q3 | clickhouse | 3839 | 358 | 3839-4032 | 1505 | 1505-1581 | 4345 | 177 | 710 | 3 | 0 | matches |
| Q4 | iceblood | 832 | 0 | 832-907 | 194 | 194-364 | 849 | 320 | 246 | 13 | 0 | matches |
| Q4 | duckdb | 1165 | 183 | 1165-1273 | 784 | 784-794 | 1654 | 241 | 244 | 6 | 0 | matches |
| Q4 | clickhouse | 2667 | 245 | 2667-2736 | 682 | 682-735 | 3135 | 179 | 409 | 2 | 0 | matches |
| Q5 | iceblood | 1693 | 0 | 1693-1696 | 366 | 366-835 | 1712 | 440 | 451 | 34 | 0 | matches |
| Q5 | duckdb | 2632 | 540 | 2632-2807 | 1741 | 1741-1770 | 3504 | 362 | 448 | 18 | 0 | matches |
| Q5 | clickhouse | 4291 | 701 | 4291-4360 | 1638 | 1638-1701 | 5172 | 145 | 809 | 6 | 0 | matches |
| Q6 | iceblood | 777 | 0 | 777-778 | 134 | 134-482 | 792 | 212 | 388 | 0 | 0 | matches |
| Q6 | duckdb | 968 | 94 | 968-1038 | 586 | 586-682 | 1377 | 259 | 375 | 3 | 0 | matches |
| Q6 | clickhouse | 2197 | 128 | 2197-2270 | 677 | 677-722 | 2474 | 78 | 514 | 1 | 0 | matches |
| Q7 | iceblood | 1540 | 0 | 1540-1636 | 323 | 323-814 | 1564 | 491 | 520 | 0 | 0 | matches |
| Q7 | duckdb | 2483 | 446 | 2483-2580 | 1833 | 1833-1939 | 3197 | 398 | 516 | 16 | 0 | matches |
| Q7 | clickhouse | 4565 | 582 | 4565-4647 | 1669 | 1669-1698 | 5320 | 137 | 853 | 6 | 0 | matches |
| Q8 | iceblood | 1812 | 0 | 1812-1964 | 325 | 325-1071 | 1834 | 568 | 621 | 0 | 0 | matches |
| Q8 | duckdb | 2998 | 627 | 2998-3168 | 2081 | 2081-2109 | 3936 | 442 | 609 | 22 | 0 | matches |
| Q8 | clickhouse | 4862 | 843 | 4862-4944 | 1826 | 1826-1879 | 5872 | 161 | 819 | 8 | 0 | row 1 column 2 is 0.0375, not 0.037569070241181966 |
| Q9 | iceblood | 3467 | 0 | 3467-3731 | 1689 | 1689-2464 | 3491 | 701 | 684 | 21 | 0 | matches |
| Q9 | duckdb | 5293 | 535 | 5293-5608 | 4201 | 4201-4300 | 6159 | 508 | 675 | 18 | 0 | matches |
| Q9 | clickhouse | 5538 | 695 | 5538-5991 | 3551 | 3551-3770 | 6441 | 169 | 812 | 6 | 0 | matches |
| Q10 | iceblood | 1399 | 0 | 1399-1464 | 396 | 396-993 | 1419 | 489 | 358 | 1 | 1 | matches |
| Q10 | duckdb | 2836 | 356 | 2836-3060 | 1835 | 1835-1849 | 3513 | 416 | 417 | 12 | 0 | matches |
| Q10 | clickhouse | 4700 | 473 | 4700-5066 | 2086 | 2086-2386 | 5353 | 189 | 643 | 4 | 0 | matches |
| Q11 | iceblood | 284 | 0 | 284-321 | 85 | 85-111 | 297 | 68 | 54 | 2 | 0 | matches |
| Q11 | duckdb | 831 | 273 | 831-869 | 496 | 496-545 | 1386 | 76 | 54 | 12 | 0 | matches |
| Q11 | clickhouse | 967 | 359 | 967-988 | 460 | 460-575 | 1470 | 42 | 69 | 6 | 0 | matches |
| Q12 | iceblood | 926 | 0 | 926-969 | 305 | 305-574 | 943 | 314 | 345 | 0 | 0 | matches |
| Q12 | duckdb | 1319 | 183 | 1319-1439 | 844 | 844-879 | 1822 | 400 | 334 | 6 | 0 | matches |
| Q12 | clickhouse | 3270 | 247 | 3270-3375 | 1421 | 1421-1557 | 3681 | 179 | 490 | 2 | 0 | matches |
| Q13 | iceblood | 1243 | 0 | 1243-1522 | 742 | 742-1155 | 1263 | 101 | 251 | 3 | 0 | matches |
| Q13 | duckdb | 2337 | 182 | 2337-2775 | 2022 | 2022-2060 | 2864 | 159 | 250 | 6 | 0 | matches |
| Q13 | clickhouse | 2408 | 241 | 2408-2537 | 1547 | 1547-1597 | 2808 | 52 | 272 | 2 | 0 | matches |
| Q14 | iceblood | 1078 | 0 | 1078-1095 | 228 | 228-789 | 1091 | 286 | 501 | 1 | 0 | matches |
| Q14 | duckdb | 1663 | 186 | 1663-1731 | 1119 | 1119-1506 | 2167 | 335 | 491 | 6 | 0 | matches |
| Q14 | clickhouse | 3321 | 247 | 3321-3585 | 1066 | 1066-1117 | 3756 | 93 | 786 | 2 | 0 | matches |
| Q15 | iceblood | 963 | 0 | 963-991 | 224 | 224-694 | 980 | 272 | 449 | 0 | 0 | matches |
| Q15 | duckdb | 1457 | 183 | 1457-1516 | 947 | 947-1058 | 1950 | 272 | 450 | 6 | 0 | matches |
| Q15 | clickhouse | 3634 | 241 | 3634-3689 | 1839 | 1839-1899 | 4035 | 89 | 649 | 3 | 0 | matches |
| Q16 | iceblood | 299 | 0 | 299-317 | 113 | 113-161 | 330 | 63 | 29 | 6 | 0 | matches |
| Q16 | duckdb | 892 | 359 | 892-931 | 624 | 624-667 | 1566 | 62 | 28 | 9 | 0 | matches |
| Q16 | clickhouse | 1069 | 467 | 1069-1154 | 466 | 466-475 | 1677 | 48 | 52 | 3 | 0 | matches |
| Q17 | iceblood | 1079 | 0 | 1079-1165 | 145 | 145-482 | 1093 | 302 | 428 | 26 | 0 | matches |
| Q17 | duckdb | 1909 | 182 | 1909-1946 | 1460 | 1460-1532 | 2405 | 341 | 420 | 7 | 0 | matches |
| Q17 | clickhouse | 4200 | 238 | 4200-4255 | 1731 | 1731-1768 | 4596 | 153 | 634 | 3 | 0 | matches |
| Q18 | iceblood | 1266 | 0 | 1266-1364 | 487 | 487-697 | 1285 | 267 | 196 | 37 | 0 | matches |
| Q18 | duckdb | 2554 | 270 | 2554-2593 | 1983 | 1983-2281 | 3126 | 239 | 197 | 10 | 0 | matches |
| Q18 | clickhouse | 3380 | 351 | 3380-3723 | 2103 | 2103-2181 | 3887 | 176 | 353 | 4 | 0 | matches |
| Q19 | iceblood | 1200 | 0 | 1200-1445 | 235 | 235-534 | 1216 | 357 | 481 | 33 | 0 | matches |
| Q19 | duckdb | 1730 | 180 | 1730-2032 | 1033 | 1033-1189 | 2224 | 442 | 485 | 6 | 0 | matches |
| Q19 | clickhouse | 4002 | 236 | 4002-4257 | 1324 | 1324-1503 | 4410 | 152 | 749 | 2 | 0 | matches |
| Q20 | iceblood | 1452 | 0 | 1452-1512 | 242 | 242-318 | 1471 | 379 | 474 | 29 | 0 | matches |
| Q20 | duckdb | 2033 | 448 | 2033-2066 | 1331 | 1331-1583 | 2776 | 398 | 471 | 15 | 0 | matches |
| Q20 | clickhouse | 3870 | 585 | 3870-4198 | 1398 | 1398-1476 | 4674 | 188 | 625 | 5 | 0 | matches |
| Q21 | iceblood | 1729 | 0 | 1729-1844 | 672 | 672-758 | 1748 | 280 | 347 | 6 | 0 | matches |
| Q21 | duckdb | 3755 | 358 | 3755-3794 | 2946 | 2946-3131 | 4449 | 325 | 337 | 14 | 0 | matches |
| Q21 | clickhouse | 5585 | 469 | 5585-5858 | 3628 | 3628-3723 | 6264 | 185 | 661 | 6 | 0 | matches |
| Q22 | iceblood | 390 | 0 | 390-412 | 92 | 92-183 | 406 | 62 | 53 | 4 | 0 | matches |
| Q22 | duckdb | 982 | 178 | 982-1017 | 781 | 781-841 | 1435 | 64 | 52 | 7 | 0 | matches |
| Q22 | clickhouse | 1245 | 242 | 1245-1260 | 604 | 604-611 | 1594 | 40 | 88 | 3 | 0 | matches |
