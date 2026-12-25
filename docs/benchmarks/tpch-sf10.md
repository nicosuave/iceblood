# TPC-H SF10

iceblood, DuckDB and ClickHouse executing identical SQL over the same Iceberg tables (`plain` layout), 2026-12-24.

## Results

Geometric mean time per query (lower is better), and the number of queries on which iceblood is faster:

Versions: iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 9163e068** | **961 ms** | **232 ms** |
| DuckDB 2.0.1 | 1,626 ms (iceblood 1.7x faster, on 22 of 22) | 1,099 ms (iceblood 4.7x faster, on 22 of 22) |
| ClickHouse 26.12.4.14 | 2,920 ms (iceblood 3.0x faster, on 22 of 22) | 1,139 ms (iceblood 4.9x faster, on 22 of 22) |

- **Regressions**: none.
- **Smallest margins vs. DuckDB**: cold Q15 (1.22x), Q4 (1.24x), Q6 (1.27x); warm Q1 (1.96x), Q12 (2.86x), Q4 (3.34x). Vs. ClickHouse: cold Q13 (2.04x), Q9 (2.11x), Q8 (2.54x); warm Q9 (2.31x), Q13 (2.46x), Q1 (3.16x).
- **I/O, cold**: iceblood reads 1.01x DuckDB's bytes with 1.00x its requests, and 0.67x ClickHouse's bytes with 2.45x its requests.
- **Warm**: iceblood's data cache also keeps Parquet pages decompressed once they are read again (#139). DuckDB and ClickHouse, as configured here, cache file contents as stored. Results are not cached.
- **Correctness**: all iceblood results match DuckDB native tables. ClickHouse differs on Q8 due to lower decimal division scale.

## Setup

| Parameter | Value |
|---|---|
| Host | 4 cores, 16 GB; engine pinned to 3 cores, `s3sim` and nginx (TLS 1.3) on the fourth |
| Object store | Simulated S3 over HTTPS: 20 ms TTFB, 100 MB/s per connection, 600 MB/s aggregate |
| Versions | iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 |
| Threads | iceblood 3, DuckDB and ClickHouse 12 |
| Data cache | iceblood and ClickHouse 4,000 MB; DuckDB default `memory_limit` (80% of RAM). No query's working set exceeds these |
| Runs per query | 2 cold processes, 3 warm runs; median reported (lower of two) |

- Cold latency excludes DuckDB's and ClickHouse's `CREATE VIEW`/`CREATE TABLE` (**Opening**), which already fetch table metadata. This favors both.
- Differences under 10% are within noise.
- DuckDB is closer, and at SF1 faster, when scanning the Parquet files directly with metadata caching enabled: see [DuckDB scan configurations](conditions.md).
- Metric definitions and simulator limitations: [apps/bench](../../apps/bench/README.md). Reproduction: [tests/benchmark](../../tests/benchmark/README.md).

## Per-query results

Versions: iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1030 | 0 | 1030-1131 | 583 | 437-987 | 1041 | 148 | 413 | 18 | 0 | matches |
| Q1 | duckdb | 1437 | 92 | 1437-1677 | 1141 | 959-1226 | 1784 | 259 | 414 | 3 | 0 | matches |
| Q1 | clickhouse | 2743 | 125 | 2743-3015 | 1842 | 1621-2020 | 2972 | 78 | 489 | 1 | 0 | matches |
| Q2 | iceblood | 347 | 0 | 347-372 | 84 | 68-99 | 358 | 108 | 51 | 10 | 0 | matches |
| Q2 | duckdb | 1079 | 438 | 1079-1108 | 616 | 614-632 | 1762 | 105 | 50 | 19 | 0 | matches |
| Q2 | clickhouse | 1395 | 570 | 1395-1535 | 467 | 466-477 | 2052 | 65 | 91 | 9 | 0 | matches |
| Q3 | iceblood | 1202 | 0 | 1202-1265 | 319 | 307-790 | 1213 | 384 | 442 | 9 | 0 | matches |
| Q3 | duckdb | 1702 | 266 | 1702-1895 | 1333 | 1322-1383 | 2172 | 359 | 438 | 9 | 0 | matches |
| Q3 | clickhouse | 3675 | 349 | 3675-3844 | 1229 | 1156-1397 | 4126 | 177 | 734 | 3 | 0 | matches |
| Q4 | iceblood | 788 | 0 | 788-813 | 196 | 178-373 | 799 | 318 | 243 | 10 | 0 | matches |
| Q4 | duckdb | 978 | 179 | 978-1076 | 655 | 644-725 | 1383 | 241 | 244 | 6 | 0 | matches |
| Q4 | clickhouse | 2501 | 236 | 2501-2561 | 664 | 616-697 | 2856 | 179 | 417 | 2 | 0 | matches |
| Q5 | iceblood | 1500 | 0 | 1500-1600 | 304 | 301-709 | 1517 | 439 | 495 | 15 | 2 | matches |
| Q5 | duckdb | 2224 | 534 | 2224-2286 | 1404 | 1356-1429 | 3010 | 436 | 493 | 18 | 0 | matches |
| Q5 | clickhouse | 4421 | 689 | 4421-4548 | 1350 | 1242-1397 | 5269 | 145 | 913 | 6 | 0 | matches |
| Q6 | iceblood | 743 | 0 | 743-766 | 99 | 95-386 | 753 | 215 | 387 | 1 | 0 | matches |
| Q6 | duckdb | 940 | 91 | 940-997 | 522 | 490-526 | 1283 | 259 | 375 | 3 | 0 | matches |
| Q6 | clickhouse | 2050 | 120 | 2050-2063 | 563 | 553-579 | 2289 | 78 | 489 | 1 | 0 | matches |
| Q7 | iceblood | 1468 | 0 | 1468-1596 | 394 | 343-871 | 1485 | 531 | 560 | 0 | 3 | matches |
| Q7 | duckdb | 2215 | 441 | 2215-2264 | 1769 | 1651-1804 | 2926 | 472 | 561 | 16 | 0 | matches |
| Q7 | clickhouse | 4513 | 569 | 4513-4697 | 1607 | 1571-1772 | 5197 | 137 | 962 | 6 | 0 | matches |
| Q8 | iceblood | 1977 | 0 | 1977-2014 | 306 | 293-855 | 1991 | 572 | 713 | 31 | 0 | matches |
| Q8 | duckdb | 2836 | 616 | 2836-2910 | 1939 | 1763-1984 | 3742 | 456 | 702 | 22 | 0 | matches |
| Q8 | clickhouse | 5021 | 799 | 5021-5103 | 1615 | 1601-1733 | 5952 | 161 | 925 | 8 | 0 | row 2 column 2 is 0.0394, not 0.03948968749183992 |
| Q9 | iceblood | 2385 | 0 | 2385-2529 | 837 | 706-1402 | 2401 | 714 | 762 | 16 | 0 | matches |
| Q9 | duckdb | 3797 | 527 | 3797-4053 | 2826 | 2763-2879 | 4626 | 507 | 751 | 18 | 0 | matches |
| Q9 | clickhouse | 5036 | 685 | 5036-5079 | 1931 | 1924-2013 | 5852 | 170 | 901 | 6 | 0 | matches |
| Q10 | iceblood | 1220 | 0 | 1220-1260 | 370 | 314-824 | 1238 | 497 | 384 | 11 | 4 | matches |
| Q10 | duckdb | 2250 | 352 | 2250-2294 | 1601 | 1548-1674 | 2845 | 430 | 435 | 12 | 0 | matches |
| Q10 | clickhouse | 4375 | 455 | 4375-4511 | 1768 | 1733-1814 | 4963 | 190 | 694 | 4 | 0 | matches |
| Q11 | iceblood | 273 | 0 | 273-306 | 72 | 70-81 | 282 | 54 | 54 | 6 | 0 | matches |
| Q11 | duckdb | 765 | 267 | 765-811 | 436 | 431-484 | 1267 | 76 | 54 | 12 | 0 | matches |
| Q11 | clickhouse | 942 | 346 | 942-1012 | 397 | 389-429 | 1411 | 42 | 69 | 6 | 0 | matches |
| Q12 | iceblood | 867 | 0 | 867-929 | 224 | 212-450 | 877 | 325 | 352 | 2 | 0 | matches |
| Q12 | duckdb | 1189 | 178 | 1189-1214 | 640 | 604-669 | 1608 | 400 | 334 | 6 | 0 | matches |
| Q12 | clickhouse | 2754 | 234 | 2754-2894 | 1264 | 1146-1279 | 3100 | 179 | 531 | 2 | 0 | matches |
| Q13 | iceblood | 1093 | 0 | 1093-1102 | 486 | 462-873 | 1107 | 133 | 272 | 4 | 0 | matches |
| Q13 | duckdb | 2588 | 180 | 2588-2923 | 2013 | 1994-2300 | 3038 | 173 | 267 | 6 | 0 | matches |
| Q13 | clickhouse | 2232 | 237 | 2232-2243 | 1197 | 1159-1228 | 2580 | 52 | 290 | 2 | 0 | matches |
| Q14 | iceblood | 1142 | 0 | 1142-1146 | 171 | 162-645 | 1153 | 300 | 550 | 9 | 7 | matches |
| Q14 | duckdb | 1506 | 178 | 1506-1551 | 982 | 931-1006 | 1953 | 335 | 540 | 6 | 0 | matches |
| Q14 | clickhouse | 3445 | 233 | 3445-3449 | 882 | 821-924 | 3795 | 93 | 864 | 2 | 0 | matches |
| Q15 | iceblood | 954 | 0 | 954-968 | 146 | 143-475 | 963 | 290 | 500 | 2 | 0 | matches |
| Q15 | duckdb | 1164 | 175 | 1164-1191 | 807 | 739-832 | 1557 | 332 | 477 | 6 | 0 | matches |
| Q15 | clickhouse | 3247 | 232 | 3247-3362 | 1280 | 1260-1298 | 3615 | 89 | 657 | 3 | 0 | matches |
| Q16 | iceblood | 288 | 0 | 288-321 | 117 | 115-137 | 316 | 64 | 29 | 7 | 0 | matches |
| Q16 | duckdb | 896 | 355 | 896-914 | 524 | 519-530 | 1507 | 63 | 28 | 9 | 0 | matches |
| Q16 | clickhouse | 1057 | 454 | 1057-1116 | 431 | 428-498 | 1620 | 47 | 56 | 3 | 0 | matches |
| Q17 | iceblood | 1091 | 0 | 1091-1132 | 138 | 130-463 | 1104 | 236 | 485 | 29 | 0 | matches |
| Q17 | duckdb | 1881 | 181 | 1881-1995 | 1302 | 1302-1329 | 2308 | 341 | 469 | 7 | 0 | matches |
| Q17 | clickhouse | 4303 | 237 | 4303-4421 | 1858 | 1700-1870 | 4674 | 153 | 724 | 3 | 0 | matches |
| Q18 | iceblood | 1230 | 0 | 1230-1254 | 468 | 430-615 | 1244 | 338 | 216 | 0 | 0 | matches |
| Q18 | duckdb | 2362 | 268 | 2362-2457 | 2061 | 1910-2095 | 2880 | 253 | 215 | 10 | 0 | matches |
| Q18 | clickhouse | 3125 | 359 | 3125-3534 | 1935 | 1867-2022 | 3638 | 176 | 372 | 4 | 0 | matches |
| Q19 | iceblood | 1267 | 0 | 1267-1365 | 176 | 174-501 | 1279 | 371 | 544 | 1 | 0 | matches |
| Q19 | duckdb | 1666 | 181 | 1666-1732 | 1072 | 1025-1260 | 2102 | 441 | 534 | 6 | 0 | matches |
| Q19 | clickhouse | 4078 | 237 | 4078-4602 | 1495 | 1469-1526 | 4433 | 152 | 855 | 2 | 0 | matches |
| Q20 | iceblood | 1386 | 0 | 1386-1419 | 184 | 167-307 | 1404 | 428 | 570 | 15 | 0 | matches |
| Q20 | duckdb | 1966 | 446 | 1966-2042 | 1177 | 1099-1269 | 2677 | 397 | 547 | 15 | 0 | matches |
| Q20 | clickhouse | 4024 | 589 | 4024-4382 | 1101 | 1081-1160 | 4766 | 189 | 709 | 5 | 0 | matches |
| Q21 | iceblood | 1722 | 0 | 1722-1823 | 754 | 732-948 | 1737 | 277 | 367 | 6 | 0 | matches |
| Q21 | duckdb | 3248 | 356 | 3248-3416 | 2657 | 2653-2683 | 3887 | 385 | 363 | 14 | 0 | matches |
| Q21 | clickhouse | 6160 | 468 | 6160-6310 | 3461 | 3202-3611 | 6766 | 185 | 779 | 6 | 0 | matches |
| Q22 | iceblood | 395 | 0 | 395-396 | 90 | 84-165 | 405 | 58 | 71 | 4 | 0 | matches |
| Q22 | duckdb | 871 | 182 | 871-875 | 549 | 530-590 | 1280 | 63 | 69 | 7 | 0 | matches |
| Q22 | clickhouse | 1173 | 239 | 1173-1360 | 623 | 514-635 | 1514 | 40 | 107 | 3 | 0 | matches |
