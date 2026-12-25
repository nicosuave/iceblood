# TPC-DS SF10

iceblood, DuckDB and ClickHouse executing identical SQL over the same Iceberg tables (`plain` layout), 2026-12-24.

## Results

Geometric mean time per query (lower is better), and the number of queries on which iceblood is faster. All 99 queries:

Versions: iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 9163e068** | **454 ms** | **138 ms** |
| DuckDB 2.0.1 | 1,333 ms (iceblood 2.9x faster, on 99 of 99) | 840 ms (iceblood 6.1x faster, on 99 of 99) |

The 93 queries that ClickHouse runs too:

Versions: iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 9163e068** | **446 ms** | **134 ms** |
| DuckDB 2.0.1 | 1,317 ms (iceblood 3.0x faster, on 93 of 93) | 825 ms (iceblood 6.2x faster, on 93 of 93) |
| ClickHouse 26.12.4.14 | 2,070 ms (iceblood 4.6x faster, on 93 of 93) | 803 ms (iceblood 6.0x faster, on 93 of 93) |

- **Regressions**: none.
- **Smallest margins vs. DuckDB**: cold Q78 (1.57x), Q65 (1.81x), Q13 (1.81x); warm Q78 (1.59x), Q97 (1.85x), Q59 (2.15x). Vs. ClickHouse: cold Q41 (1.75x), Q65 (2.52x), Q5 (2.61x); warm Q78 (1.94x), Q65 (2.30x), Q97 (2.53x).
- **I/O, cold**: iceblood reads 1.00x DuckDB's bytes with 1.03x its requests, and 0.47x ClickHouse's bytes with 1.78x its requests.
- **Over 10% more bytes than DuckDB**: Q2 (67 vs. 43 MB), Q16 (36 vs. 30 MB), Q17 (182 vs. 122 MB), Q20 (23 vs. 20 MB), Q32 (24 vs. 21 MB), Q40 (31 vs. 26 MB), Q91 (18 vs. 16 MB), Q99 (20 vs. 18 MB).
- **Warm**: iceblood's data cache also keeps Parquet pages decompressed once they are read again (#139). DuckDB and ClickHouse, as configured here, cache file contents as stored. Results are not cached.
- **Correctness**: all iceblood results match DuckDB native tables. ClickHouse rejects Q36, Q47, Q49, Q57, Q66 and Q75. Q36 runs with `prefer_column_name_to_alias = 1` (iceblood was 3.8x faster cold on 2026-12-23), a setting that breaks five other queries. ClickHouse differs on Q2, Q58, Q59, Q78 due to lower decimal division scale.

## Setup

| Parameter | Value |
|---|---|
| Host | 4 cores, 16 GB; engine pinned to 3 cores, `s3sim` and nginx (TLS 1.3) on the fourth |
| Object store | Simulated S3 over HTTPS: 20 ms TTFB, 100 MB/s per connection, 600 MB/s aggregate |
| Versions | iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 |
| Threads | iceblood 3, DuckDB and ClickHouse 12 |
| Data cache | iceblood and ClickHouse 4,000 MB; DuckDB default `memory_limit` (80% of RAM). No query's working set exceeds these |
| Runs per query | 2 cold processes, 2 warm runs; median reported (lower of two) |

- Cold latency excludes DuckDB's and ClickHouse's `CREATE VIEW`/`CREATE TABLE` (**Opening**), which already fetch table metadata. This favors both.
- Differences under 10% are within noise.
- DuckDB is closer, and at SF1 faster, when scanning the Parquet files directly with metadata caching enabled: see [DuckDB scan configurations](conditions.md).
- Metric definitions and simulator limitations: [apps/bench](../../apps/bench/README.md). Reproduction: [tests/benchmark](../../tests/benchmark/README.md).

## Per-query results

Versions: iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#iceberg-on-simulated-s3)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 241 | 0 | 241-243 | 93 | 93-111 | 251 | 52 | 23 | 8 | 0 | matches |
| Q1 | duckdb | 795 | 356 | 795-826 | 421 | 421-422 | 1432 | 57 | 23 | 12 | 0 | matches |
| Q1 | clickhouse | 1218 | 465 | 1218-1230 | 531 | 531-639 | 1781 | 47 | 52 | 6 | 0 | matches |
| Q2 | iceblood | 316 | 0 | 316-327 | 161 | 161-201 | 329 | 99 | 67 | 4 | 0 | matches |
| Q2 | duckdb | 688 | 268 | 688-704 | 411 | 411-439 | 1201 | 78 | 43 | 11 | 0 | matches |
| Q2 | clickhouse | 827 | 350 | 827-890 | 458 | 458-503 | 1284 | 68 | 91 | 8 | 0 | row 1 column 6 is 3.37, not 3.38 |
| Q3 | iceblood | 411 | 0 | 411-443 | 70 | 70-152 | 424 | 173 | 160 | 8 | 0 | matches |
| Q3 | duckdb | 786 | 267 | 786-797 | 419 | 419-441 | 1268 | 184 | 159 | 9 | 0 | matches |
| Q3 | clickhouse | 1383 | 351 | 1383-1396 | 302 | 302-333 | 1828 | 93 | 242 | 3 | 0 | matches |
| Q4 | iceblood | 1576 | 0 | 1576-1726 | 598 | 598-951 | 1589 | 592 | 512 | 0 | 0 | matches |
| Q4 | duckdb | 3169 | 449 | 3169-3439 | 2526 | 2526-2700 | 3895 | 385 | 492 | 19 | 0 | matches |
| Q4 | clickhouse | 7746 | 582 | 7746-7877 | 3930 | 3930-4931 | 8467 | 197 | 730 | 54 | 0 | matches |
| Q5 | iceblood | 802 | 0 | 802-829 | 195 | 195-388 | 816 | 453 | 310 | 27 | 0 | matches |
| Q5 | duckdb | 2111 | 895 | 2111-2133 | 1379 | 1379-1477 | 3292 | 415 | 329 | 33 | 0 | matches |
| Q5 | clickhouse | 2091 | 1151 | 2091-2109 | 886 | 886-1044 | 3387 | 291 | 608 | 14 | 2 | matches |
| Q6 | iceblood | 359 | 0 | 359-378 | 79 | 79-116 | 368 | 161 | 101 | 5 | 0 | matches |
| Q6 | duckdb | 1198 | 447 | 1198-1202 | 739 | 739-770 | 1899 | 153 | 96 | 17 | 0 | matches |
| Q6 | clickhouse | 1413 | 580 | 1413-1416 | 487 | 487-508 | 2099 | 87 | 160 | 7 | 0 | matches |
| Q7 | iceblood | 697 | 0 | 697-720 | 180 | 180-304 | 707 | 346 | 298 | 3 | 2 | matches |
| Q7 | duckdb | 1382 | 447 | 1382-1400 | 801 | 801-866 | 2083 | 318 | 295 | 15 | 0 | matches |
| Q7 | clickhouse | 2544 | 581 | 2544-2575 | 976 | 976-1065 | 3250 | 112 | 484 | 5 | 0 | matches |
| Q8 | iceblood | 427 | 0 | 427-453 | 114 | 114-204 | 437 | 204 | 100 | 8 | 0 | matches |
| Q8 | duckdb | 1145 | 447 | 1145-1170 | 664 | 664-735 | 1877 | 207 | 101 | 16 | 0 | matches |
| Q8 | clickhouse | 1519 | 585 | 1519-1637 | 415 | 415-437 | 2209 | 120 | 185 | 6 | 0 | matches |
| Q9 | iceblood | 567 | 0 | 567-633 | 284 | 284-527 | 579 | 116 | 138 | 4 | 0 | matches |
| Q9 | duckdb | 2633 | 179 | 2633-2834 | 2437 | 2437-2524 | 3093 | 157 | 139 | 20 | 0 | matches |
| Q9 | clickhouse | 3974 | 237 | 3974-4332 | 2863 | 2863-2947 | 4309 | 126 | 237 | 16 | 0 | matches |
| Q10 | iceblood | 367 | 0 | 367-369 | 104 | 104-172 | 378 | 177 | 45 | 18 | 2 | matches |
| Q10 | duckdb | 1470 | 621 | 1470-1476 | 765 | 765-786 | 2378 | 169 | 41 | 23 | 0 | matches |
| Q10 | clickhouse | 2107 | 812 | 2107-2155 | 635 | 635-650 | 3031 | 126 | 230 | 9 | 0 | matches |
| Q11 | iceblood | 957 | 0 | 957-978 | 421 | 421-564 | 967 | 272 | 205 | 15 | 0 | matches |
| Q11 | duckdb | 2140 | 357 | 2140-2183 | 1585 | 1585-1642 | 2768 | 246 | 202 | 14 | 0 | matches |
| Q11 | clickhouse | 4618 | 469 | 4618-4674 | 2464 | 2464-2872 | 5225 | 176 | 451 | 24 | 0 | matches |
| Q12 | iceblood | 246 | 0 | 246-267 | 55 | 55-92 | 255 | 64 | 44 | 9 | 0 | matches |
| Q12 | duckdb | 606 | 269 | 606-622 | 317 | 317-324 | 1124 | 72 | 44 | 9 | 0 | matches |
| Q12 | clickhouse | 766 | 348 | 766-787 | 175 | 175-191 | 1219 | 46 | 81 | 3 | 0 | matches |
| Q13 | iceblood | 1005 | 0 | 1005-1013 | 276 | 276-430 | 1019 | 420 | 392 | 21 | 0 | matches |
| Q13 | duckdb | 1820 | 537 | 1820-1964 | 1219 | 1219-1234 | 2623 | 331 | 386 | 18 | 0 | matches |
| Q13 | clickhouse | 3516 | 690 | 3516-3555 | 1040 | 1040-1123 | 4347 | 134 | 707 | 6 | 0 | matches |
| Q14 | iceblood | 1046 | 0 | 1046-1104 | 618 | 618-657 | 1059 | 376 | 253 | 20 | 0 | matches |
| Q14 | duckdb | 3608 | 533 | 3608-4189 | 2941 | 2941-3316 | 4441 | 334 | 259 | 35 | 0 | matches |
| Q14 | clickhouse | 28072 | 690 | 28072-28409 | 30797 | 30797-31691 | 28881 | 302 | 610 | 57 | 0 | matches |
| Q15 | iceblood | 204 | 0 | 204-207 | 72 | 72-81 | 214 | 66 | 13 | 22 | 9 | matches |
| Q15 | duckdb | 832 | 354 | 832-838 | 458 | 458-479 | 1420 | 61 | 18 | 12 | 0 | matches |
| Q15 | clickhouse | 888 | 462 | 888-920 | 327 | 327-363 | 1466 | 56 | 59 | 4 | 0 | matches |
| Q16 | iceblood | 215 | 0 | 215-216 | 38 | 38-65 | 226 | 88 | 36 | 20 | 4 | matches |
| Q16 | duckdb | 888 | 445 | 888-899 | 467 | 467-481 | 1568 | 92 | 30 | 16 | 0 | matches |
| Q16 | clickhouse | 1225 | 577 | 1225-1231 | 378 | 378-421 | 1922 | 69 | 98 | 6 | 0 | matches |
| Q17 | iceblood | 786 | 0 | 786-797 | 230 | 230-286 | 799 | 312 | 182 | 14 | 1 | matches |
| Q17 | duckdb | 1539 | 539 | 1539-1571 | 813 | 813-827 | 2329 | 276 | 122 | 20 | 0 | matches |
| Q17 | clickhouse | 2699 | 690 | 2699-2736 | 916 | 916-967 | 3524 | 118 | 368 | 8 | 0 | matches |
| Q18 | iceblood | 369 | 0 | 369-390 | 137 | 137-230 | 387 | 119 | 58 | 17 | 2 | matches |
| Q18 | duckdb | 1366 | 538 | 1366-1391 | 731 | 731-749 | 2188 | 106 | 54 | 19 | 0 | matches |
| Q18 | clickhouse | 2083 | 701 | 2083-2170 | 754 | 754-830 | 2898 | 112 | 325 | 7 | 0 | matches |
| Q19 | iceblood | 528 | 0 | 528-533 | 132 | 132-253 | 544 | 272 | 185 | 6 | 0 | matches |
| Q19 | duckdb | 1490 | 536 | 1490-1559 | 875 | 875-919 | 2343 | 249 | 183 | 18 | 0 | matches |
| Q19 | clickhouse | 2196 | 696 | 2196-2472 | 630 | 630-677 | 3019 | 122 | 310 | 6 | 0 | matches |
| Q20 | iceblood | 218 | 0 | 218-228 | 43 | 43-61 | 228 | 68 | 23 | 14 | 4 | matches |
| Q20 | duckdb | 583 | 269 | 583-601 | 299 | 299-312 | 1136 | 51 | 20 | 9 | 0 | matches |
| Q20 | clickhouse | 878 | 355 | 878-1072 | 276 | 276-325 | 1355 | 59 | 72 | 12 | 28 | matches |
| Q21 | iceblood | 184 | 0 | 184-184 | 46 | 46-62 | 193 | 50 | 16 | 8 | 0 | matches |
| Q21 | duckdb | 687 | 360 | 687-688 | 352 | 352-365 | 1313 | 51 | 16 | 12 | 0 | matches |
| Q21 | clickhouse | 938 | 474 | 938-946 | 319 | 319-350 | 1502 | 39 | 26 | 4 | 0 | matches |
| Q22 | iceblood | 359 | 0 | 359-359 | 173 | 173-191 | 369 | 60 | 48 | 6 | 0 | matches |
| Q22 | duckdb | 2725 | 270 | 2725-3068 | 2331 | 2331-2422 | 3246 | 64 | 48 | 9 | 0 | matches |
| Q22 | clickhouse | 2827 | 355 | 2827-2945 | 2129 | 2129-2346 | 3294 | 35 | 58 | 3 | 0 | matches |
| Q23 | iceblood | 1783 | 0 | 1783-1900 | 1275 | 1275-1412 | 1798 | 374 | 248 | 14 | 0 | matches |
| Q23 | duckdb | 6434 | 536 | 6434-6816 | 5626 | 5626-5987 | 7271 | 316 | 245 | 26 | 0 | matches |
| Q23 | clickhouse | 11235 | 695 | 11235-11557 | 5952 | 5952-6159 | 12079 | 186 | 720 | 21 | 0 | matches |
| Q24 | iceblood | 609 | 0 | 609-621 | 111 | 111-242 | 620 | 249 | 201 | 14 | 0 | matches |
| Q24 | duckdb | 1625 | 532 | 1625-1735 | 1106 | 1106-1123 | 2403 | 259 | 196 | 18 | 0 | matches |
| Q24 | clickhouse | 2899 | 693 | 2899-2928 | 1084 | 1084-1156 | 3720 | 136 | 363 | 12 | 0 | matches |
| Q25 | iceblood | 546 | 0 | 546-572 | 164 | 164-226 | 555 | 283 | 119 | 29 | 6 | matches |
| Q25 | duckdb | 1417 | 538 | 1417-1419 | 727 | 727-734 | 2199 | 236 | 115 | 20 | 0 | matches |
| Q25 | clickhouse | 2971 | 699 | 2971-2992 | 839 | 839-899 | 3785 | 130 | 454 | 8 | 0 | matches |
| Q26 | iceblood | 303 | 0 | 303-320 | 84 | 84-124 | 313 | 111 | 84 | 24 | 0 | matches |
| Q26 | duckdb | 883 | 449 | 883-902 | 489 | 489-504 | 1574 | 116 | 81 | 15 | 0 | matches |
| Q26 | clickhouse | 1601 | 588 | 1601-1615 | 540 | 540-566 | 2317 | 95 | 262 | 5 | 0 | matches |
| Q27 | iceblood | 667 | 0 | 667-680 | 146 | 146-288 | 679 | 311 | 278 | 20 | 0 | matches |
| Q27 | duckdb | 1374 | 448 | 1374-1382 | 799 | 799-831 | 2086 | 347 | 267 | 15 | 0 | matches |
| Q27 | clickhouse | 3630 | 584 | 3630-3991 | 2972 | 2972-2978 | 4337 | 151 | 771 | 7 | 0 | matches |
| Q28 | iceblood | 722 | 0 | 722-739 | 441 | 441-589 | 734 | 108 | 163 | 1 | 0 | matches |
| Q28 | duckdb | 2224 | 93 | 2224-2269 | 1939 | 1939-2278 | 2596 | 137 | 163 | 8 | 0 | matches |
| Q28 | clickhouse | 3334 | 125 | 3334-3470 | 2703 | 2703-2757 | 3606 | 79 | 236 | 6 | 0 | matches |
| Q29 | iceblood | 665 | 0 | 665-669 | 190 | 190-298 | 676 | 315 | 157 | 20 | 1 | matches |
| Q29 | duckdb | 1718 | 537 | 1718-1734 | 909 | 909-948 | 2517 | 351 | 178 | 18 | 3 | matches |
| Q29 | clickhouse | 2803 | 703 | 2803-2856 | 898 | 898-913 | 3642 | 134 | 433 | 8 | 0 | matches |
| Q30 | iceblood | 282 | 0 | 282-293 | 87 | 87-104 | 292 | 59 | 23 | 9 | 0 | matches |
| Q30 | duckdb | 849 | 361 | 849-867 | 479 | 479-503 | 1454 | 57 | 22 | 13 | 0 | matches |
| Q30 | clickhouse | 1234 | 463 | 1234-1297 | 532 | 532-551 | 1786 | 45 | 35 | 8 | 1 | matches |
| Q31 | iceblood | 527 | 0 | 527-582 | 202 | 202-326 | 538 | 236 | 133 | 6 | 0 | matches |
| Q31 | duckdb | 1337 | 361 | 1337-1430 | 870 | 870-887 | 1948 | 199 | 133 | 14 | 0 | matches |
| Q31 | clickhouse | 3202 | 468 | 3202-3276 | 1607 | 1607-1647 | 3785 | 140 | 361 | 18 | 0 | matches |
| Q32 | iceblood | 169 | 0 | 169-173 | 24 | 24-30 | 180 | 70 | 24 | 16 | 6 | matches |
| Q32 | duckdb | 587 | 270 | 587-609 | 315 | 315-320 | 1112 | 57 | 21 | 11 | 0 | matches |
| Q32 | clickhouse | 970 | 353 | 970-976 | 282 | 282-291 | 1439 | 66 | 102 | 5 | 0 | matches |
| Q33 | iceblood | 640 | 0 | 640-670 | 142 | 142-268 | 652 | 348 | 240 | 0 | 0 | matches |
| Q33 | duckdb | 1557 | 535 | 1557-1609 | 1011 | 1011-1072 | 2382 | 320 | 238 | 27 | 0 | matches |
| Q33 | clickhouse | 2198 | 695 | 2198-2419 | 1062 | 1062-1078 | 3023 | 178 | 513 | 24 | 29 | matches |
| Q34 | iceblood | 273 | 0 | 273-308 | 90 | 90-148 | 285 | 198 | 50 | 10 | 0 | matches |
| Q34 | duckdb | 1114 | 445 | 1114-1140 | 638 | 638-650 | 1789 | 233 | 51 | 15 | 0 | matches |
| Q34 | clickhouse | 1514 | 576 | 1514-1567 | 447 | 447-455 | 2217 | 83 | 237 | 5 | 0 | matches |
| Q35 | iceblood | 462 | 0 | 462-494 | 228 | 228-262 | 474 | 179 | 45 | 20 | 2 | matches |
| Q35 | duckdb | 1462 | 619 | 1462-1471 | 929 | 929-976 | 2309 | 171 | 41 | 23 | 0 | matches |
| Q35 | clickhouse | 2213 | 804 | 2213-2388 | 802 | 802-812 | 3126 | 126 | 230 | 9 | 0 | matches |
| Q36 | iceblood | 603 | 0 | 603-679 | 164 | 164-309 | 613 | 255 | 256 | 23 | 0 | matches |
| Q36 | duckdb | 1219 | 356 | 1219-1300 | 783 | 783-805 | 1838 | 310 | 248 | 12 | 0 | matches |
| Q36 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 184. DB::Exception: Aggregate function sum(ss_net_profit) AS ss_net_profit is found inside another aggregate function in query. (ILLEGAL_AGGREGATION) |
| Q37 | iceblood | 225 | 0 | 225-228 | 28 | 28-53 | 236 | 87 | 41 | 8 | 0 | matches |
| Q37 | duckdb | 752 | 353 | 752-772 | 341 | 341-396 | 1342 | 83 | 41 | 12 | 0 | matches |
| Q37 | clickhouse | 1020 | 460 | 1020-1020 | 299 | 299-325 | 1564 | 57 | 71 | 4 | 0 | matches |
| Q38 | iceblood | 549 | 0 | 549-611 | 432 | 432-459 | 559 | 173 | 45 | 12 | 0 | matches |
| Q38 | duckdb | 1623 | 444 | 1623-1689 | 1188 | 1188-1192 | 2345 | 157 | 41 | 19 | 0 | matches |
| Q38 | clickhouse | 2215 | 576 | 2215-2295 | 1151 | 1151-1234 | 2906 | 112 | 242 | 9 | 0 | matches |
| Q39 | iceblood | 395 | 0 | 395-449 | 234 | 234-252 | 418 | 45 | 13 | 8 | 0 | matches |
| Q39 | duckdb | 1063 | 356 | 1063-1103 | 741 | 741-820 | 1697 | 48 | 12 | 12 | 0 | matches |
| Q39 | clickhouse | 1209 | 466 | 1209-1291 | 671 | 671-734 | 1790 | 43 | 17 | 8 | 0 | matches |
| Q40 | iceblood | 224 | 0 | 224-225 | 41 | 41-53 | 235 | 100 | 31 | 23 | 6 | matches |
| Q40 | duckdb | 811 | 447 | 811-829 | 407 | 407-412 | 1488 | 81 | 26 | 15 | 0 | matches |
| Q40 | clickhouse | 1311 | 582 | 1311-1328 | 253 | 253-271 | 1997 | 75 | 74 | 5 | 0 | matches |
| Q41 | iceblood | 124 | 0 | 124-132 | 26 | 26-28 | 133 | 11 | 0 | 2 | 0 | matches |
| Q41 | duckdb | 254 | 92 | 254-255 | 126 | 126-132 | 598 | 16 | 0 | 4 | 0 | matches |
| Q41 | clickhouse | 217 | 122 | 217-217 | 95 | 95-96 | 430 | 11 | 2 | 2 | 0 | matches |
| Q42 | iceblood | 445 | 0 | 445-498 | 94 | 94-168 | 457 | 180 | 163 | 0 | 0 | matches |
| Q42 | duckdb | 814 | 272 | 814-859 | 468 | 468-474 | 1391 | 184 | 159 | 9 | 0 | matches |
| Q42 | clickhouse | 1505 | 356 | 1505-1607 | 411 | 411-451 | 1988 | 93 | 242 | 3 | 0 | matches |
| Q43 | iceblood | 288 | 0 | 288-297 | 106 | 106-153 | 302 | 126 | 68 | 5 | 0 | matches |
| Q43 | duckdb | 793 | 272 | 793-829 | 483 | 483-543 | 1337 | 153 | 69 | 9 | 0 | matches |
| Q43 | clickhouse | 1292 | 355 | 1292-1334 | 374 | 374-391 | 1762 | 120 | 170 | 3 | 0 | matches |
| Q44 | iceblood | 482 | 0 | 482-497 | 149 | 149-198 | 491 | 175 | 174 | 24 | 0 | matches |
| Q44 | duckdb | 1452 | 181 | 1452-1501 | 1179 | 1179-1236 | 1906 | 206 | 174 | 10 | 0 | matches |
| Q44 | clickhouse | 1966 | 240 | 1966-1986 | 865 | 865-971 | 2325 | 117 | 302 | 6 | 0 | matches |
| Q45 | iceblood | 246 | 0 | 246-250 | 66 | 66-86 | 257 | 87 | 41 | 9 | 0 | matches |
| Q45 | duckdb | 1023 | 446 | 1023-1030 | 576 | 576-587 | 1734 | 89 | 40 | 16 | 0 | matches |
| Q45 | clickhouse | 1124 | 577 | 1124-1152 | 288 | 288-301 | 1793 | 67 | 79 | 6 | 0 | matches |
| Q46 | iceblood | 628 | 0 | 628-662 | 223 | 223-385 | 640 | 337 | 182 | 4 | 0 | matches |
| Q46 | duckdb | 1774 | 533 | 1774-1794 | 1052 | 1052-1166 | 2589 | 305 | 183 | 19 | 0 | matches |
| Q46 | clickhouse | 2366 | 702 | 2366-2923 | 756 | 756-897 | 3181 | 130 | 397 | 7 | 0 | matches |
| Q47 | iceblood | 576 | 0 | 576-654 | 358 | 358-437 | 589 | 174 | 136 | 6 | 0 | matches |
| Q47 | duckdb | 2003 | 360 | 2003-2120 | 1447 | 1447-1566 | 2626 | 194 | 137 | 12 | 0 | matches |
| Q47 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 47. DB::Exception: Unknown expression or function identifier `d_year`. In scope WITH v1 AS (SELECT i_category, i_brand, s_store_name, s_company_name, d_year, d_moy, sum(ss_sales_price) AS sum_sales, avg(sum(ss_sales_price)) OVER (PARTITION BY i_category, i_brand, s_store_name, s_company_name, d_year) AS avg_monthly_sales, rank() OVER (PARTITION BY i_category, i_brand, s_store_name, s_company_name ORDER BY d_year ASC, d_moy ASC) AS rn FROM item, store_sales, date_dim, store WHERE (ss_item_sk = i_item_sk) AND (ss_sold_date_sk = d_date_sk) AND (ss_store_sk = s_store_sk) AND ((d_year = 1999) OR ((d_year = (1999 - 1)) AND (d_moy = 12)) OR ((d_year = (1999 + 1)) AND (d_moy = 1))) GROUP BY i_category, i_brand, s_store_name, s_company_name, d_year, d_moy), v2 AS (SELECT v1.i_category, v1.i_brand, v1.s_store_name, v1.s_company_name, v1.d_year, v1.d_moy, v1.avg_monthly_sales, v1.sum_sales, v1_lag.sum_sales AS psum, v1_lead.sum_sales AS nsum FROM v1, v1 AS v1_lag, v1 AS v1_lead WHERE (v1.i_category = v1_lag.i_category) AND (v1.i_category = v1_lead.i_category) AND (v1.i_brand = v1_lag.i_brand) AND (v1.i_brand = v1_lead.i_brand) AND (v1.s_store_name = v1_lag.s_store_name) AND (v1.s_store_name = v1_lead.s_store_name) AND (v1.s_company_name = v1_lag.s_company_name) AND (v1.s_company_name = v1_lead.s_company_name) AND (v1.rn = (v1_lag.rn + 1)) AND (v1.rn = (v1_lead.rn - 1))) SELECT * FROM v2 WHERE (d_year = 1999) AND (avg_monthly_sales > 0) AND (multiIf(avg_monthly_sales > 0, abs(sum_sales - avg_monthly_sales) / avg_monthly_sales, NULL) > 0.1) ORDER BY sum_sales - avg_monthly_sales ASC, 1 ASC, 2 ASC, 3 ASC, 4 ASC, 5 ASC, 6 ASC, 7 ASC, 8 ASC, 9 ASC, 10 ASC LIMIT 100. (UNKNOWN_IDENTIFIER) |
| Q48 | iceblood | 688 | 0 | 688-702 | 178 | 178-230 | 699 | 275 | 212 | 11 | 0 | matches |
| Q48 | duckdb | 1365 | 442 | 1365-1434 | 942 | 942-959 | 2043 | 263 | 213 | 15 | 0 | matches |
| Q48 | clickhouse | 2930 | 583 | 2930-3028 | 1007 | 1007-1018 | 3656 | 97 | 517 | 5 | 0 | matches |
| Q49 | iceblood | 906 | 0 | 906-911 | 165 | 165-352 | 917 | 448 | 385 | 0 | 2 | matches |
| Q49 | duckdb | 1725 | 801 | 1725-1767 | 1219 | 1219-1274 | 2782 | 430 | 417 | 23 | 0 | matches |
| Q49 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 47. DB::Exception: Unknown expression identifier `catalog.item`. Maybe you meant: ['CATALOG.item']. In scope SELECT 'catalog' AS channel, catalog.item, catalog.return_ratio, catalog.return_rank, catalog.currency_rank FROM (SELECT item, return_ratio, currency_ratio, rank() OVER (ORDER BY return_ratio ASC) AS return_rank, rank() OVER (ORDER BY currency_ratio ASC) AS currency_rank FROM (SELECT cs.cs_item_sk AS item, (CAST(sum(coalesce(cr.cr_return_quantity, 0)), 'decimal(15, 4)') / CAST(sum(coalesce(cs.cs_quantity, 0)), 'decimal(15, 4)')) AS return_ratio, (CAST(sum(coalesce(cr.cr_return_amount, 0)), 'decimal(15, 4)') / CAST(sum(coalesce(cs.cs_net_paid, 0)), 'decimal(15, 4)')) AS currency_ratio FROM catalog_sales AS cs LEFT JOIN catalog_returns AS cr ON ((cs.cs_order_number = cr.cr_order_number) AND (cs.cs_item_sk = cr.cr_item_sk)), date_dim WHERE (cr.cr_return_amount > 10000) AND (cs.cs_net_profit > 1) AND (cs.cs_net_paid > 0) AND (cs.cs_quantity > 0) AND (cs_sold_date_sk = d_date_sk) AND (d_year = 2001) AND (d_moy = 12) GROUP BY cs.cs_item_sk) AS in_cat) AS CATALOG WHERE ((catalog.return_rank <= 10) OR (catalog.currency_rank <= 10)). (UNKNOWN_IDENTIFIER) |
| Q50 | iceblood | 502 | 0 | 502-524 | 128 | 128-188 | 513 | 193 | 128 | 8 | 0 | matches |
| Q50 | duckdb | 1254 | 360 | 1254-1353 | 848 | 848-887 | 1857 | 209 | 129 | 13 | 0 | matches |
| Q50 | clickhouse | 1685 | 468 | 1685-1695 | 443 | 443-458 | 2269 | 81 | 270 | 5 | 0 | matches |
| Q51 | iceblood | 1284 | 0 | 1284-1389 | 909 | 909-1006 | 1295 | 157 | 167 | 5 | 0 | matches |
| Q51 | duckdb | 3111 | 356 | 3111-3464 | 3108 | 3108-3209 | 3725 | 189 | 165 | 10 | 0 | matches |
| Q51 | clickhouse | 3636 | 465 | 3636-3689 | 2386 | 2386-2398 | 4234 | 116 | 281 | 4 | 0 | matches |
| Q52 | iceblood | 424 | 0 | 424-440 | 79 | 79-147 | 437 | 179 | 159 | 12 | 1 | matches |
| Q52 | duckdb | 769 | 268 | 769-790 | 421 | 421-462 | 1304 | 184 | 159 | 9 | 0 | matches |
| Q52 | clickhouse | 1445 | 350 | 1445-1523 | 376 | 376-401 | 1909 | 93 | 242 | 3 | 0 | matches |
| Q53 | iceblood | 438 | 0 | 438-456 | 108 | 108-127 | 449 | 193 | 137 | 8 | 0 | matches |
| Q53 | duckdb | 952 | 359 | 952-953 | 597 | 597-601 | 1575 | 195 | 137 | 12 | 0 | matches |
| Q53 | clickhouse | 1658 | 464 | 1658-1685 | 487 | 487-515 | 2226 | 102 | 278 | 4 | 0 | matches |
| Q54 | iceblood | 352 | 0 | 352-400 | 87 | 87-122 | 362 | 226 | 78 | 15 | 0 | matches |
| Q54 | duckdb | 1485 | 708 | 1485-1545 | 849 | 849-891 | 2454 | 250 | 140 | 27 | 0 | matches |
| Q54 | clickhouse | 2592 | 923 | 2592-2765 | 799 | 799-831 | 3638 | 180 | 397 | 14 | 8 | matches |
| Q55 | iceblood | 432 | 0 | 432-444 | 95 | 95-167 | 444 | 173 | 159 | 8 | 1 | matches |
| Q55 | duckdb | 796 | 270 | 796-807 | 462 | 462-487 | 1348 | 184 | 159 | 9 | 0 | matches |
| Q55 | clickhouse | 1491 | 352 | 1491-1546 | 438 | 438-463 | 1969 | 93 | 242 | 3 | 0 | matches |
| Q56 | iceblood | 622 | 0 | 622-685 | 140 | 140-254 | 637 | 318 | 244 | 32 | 3 | matches |
| Q56 | duckdb | 1597 | 535 | 1597-1601 | 997 | 997-1067 | 2412 | 324 | 241 | 27 | 0 | matches |
| Q56 | clickhouse | 2406 | 696 | 2406-2463 | 1091 | 1091-1152 | 3259 | 166 | 456 | 19 | 14 | matches |
| Q57 | iceblood | 313 | 0 | 313-322 | 161 | 161-175 | 324 | 99 | 26 | 15 | 2 | matches |
| Q57 | duckdb | 1253 | 359 | 1253-1351 | 880 | 880-902 | 1867 | 79 | 29 | 12 | 0 | matches |
| Q57 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 47. DB::Exception: Unknown expression or function identifier `d_year`. In scope WITH v1 AS (SELECT i_category, i_brand, cc_name, d_year, d_moy, sum(cs_sales_price) AS sum_sales, avg(sum(cs_sales_price)) OVER (PARTITION BY i_category, i_brand, cc_name, d_year) AS avg_monthly_sales, rank() OVER (PARTITION BY i_category, i_brand, cc_name ORDER BY d_year ASC, d_moy ASC) AS rn FROM item, catalog_sales, date_dim, call_center WHERE (cs_item_sk = i_item_sk) AND (cs_sold_date_sk = d_date_sk) AND (cc_call_center_sk = cs_call_center_sk) AND ((d_year = 1999) OR ((d_year = (1999 - 1)) AND (d_moy = 12)) OR ((d_year = (1999 + 1)) AND (d_moy = 1))) GROUP BY i_category, i_brand, cc_name, d_year, d_moy), v2 AS (SELECT v1.i_category, v1.i_brand, v1.cc_name, v1.d_year, v1.d_moy, v1.avg_monthly_sales, v1.sum_sales, v1_lag.sum_sales AS psum, v1_lead.sum_sales AS nsum FROM v1, v1 AS v1_lag, v1 AS v1_lead WHERE (v1.i_category = v1_lag.i_category) AND (v1.i_category = v1_lead.i_category) AND (v1.i_brand = v1_lag.i_brand) AND (v1.i_brand = v1_lead.i_brand) AND (v1.cc_name = v1_lag.cc_name) AND (v1.cc_name = v1_lead.cc_name) AND (v1.rn = (v1_lag.rn + 1)) AND (v1.rn = (v1_lead.rn - 1))) SELECT * FROM v2 WHERE (d_year = 1999) AND (avg_monthly_sales > 0) AND (multiIf(avg_monthly_sales > 0, abs(sum_sales - avg_monthly_sales) / avg_monthly_sales, NULL) > 0.1) ORDER BY sum_sales - avg_monthly_sales ASC NULLS FIRST, 1 ASC, 2 ASC, 3 ASC, 4 ASC, 5 ASC, 6 ASC, 7 ASC, 8 ASC, 9 ASC LIMIT 100. (UNKNOWN_IDENTIFIER) |
| Q58 | iceblood | 563 | 0 | 563-597 | 168 | 168-296 | 575 | 242 | 217 | 23 | 0 | matches |
| Q58 | duckdb | 1565 | 446 | 1565-1567 | 949 | 949-999 | 2260 | 269 | 219 | 25 | 0 | matches |
| Q58 | clickhouse | 2465 | 582 | 2465-2514 | 932 | 932-945 | 3152 | 164 | 370 | 20 | 16 | row 1 column 3 is 105, not 105.74994999121058 |
| Q59 | iceblood | 532 | 0 | 532-594 | 378 | 378-447 | 543 | 124 | 68 | 6 | 0 | matches |
| Q59 | duckdb | 1078 | 268 | 1078-1100 | 812 | 812-829 | 1593 | 127 | 69 | 12 | 0 | matches |
| Q59 | clickhouse | 1980 | 351 | 1980-2135 | 1174 | 1174-1185 | 2432 | 125 | 170 | 8 | 0 | row 1 column 4 is 0.82, not 0.8297201463409137 |
| Q60 | iceblood | 675 | 0 | 675-685 | 177 | 177-266 | 687 | 313 | 236 | 34 | 6 | matches |
| Q60 | duckdb | 1582 | 534 | 1582-1596 | 1034 | 1034-1053 | 2382 | 321 | 238 | 27 | 0 | matches |
| Q60 | clickhouse | 2510 | 694 | 2510-2684 | 1152 | 1152-1192 | 3324 | 177 | 512 | 23 | 27 | matches |
| Q61 | iceblood | 801 | 0 | 801-808 | 255 | 255-260 | 814 | 272 | 222 | 12 | 0 | matches |
| Q61 | duckdb | 1990 | 617 | 1990-2035 | 1359 | 1359-1437 | 2879 | 321 | 215 | 27 | 0 | matches |
| Q61 | clickhouse | 3213 | 803 | 3213-3268 | 1487 | 1487-1562 | 4137 | 166 | 340 | 13 | 0 | matches |
| Q62 | iceblood | 204 | 0 | 204-204 | 68 | 68-76 | 213 | 71 | 25 | 10 | 0 | matches |
| Q62 | duckdb | 815 | 447 | 815-821 | 462 | 462-501 | 1527 | 76 | 25 | 15 | 0 | matches |
| Q62 | clickhouse | 864 | 579 | 864-871 | 330 | 330-337 | 1545 | 62 | 48 | 5 | 0 | matches |
| Q63 | iceblood | 426 | 0 | 426-427 | 115 | 115-136 | 439 | 187 | 137 | 9 | 0 | matches |
| Q63 | duckdb | 958 | 360 | 958-998 | 614 | 614-637 | 1568 | 196 | 137 | 12 | 0 | matches |
| Q63 | clickhouse | 1718 | 467 | 1718-1773 | 453 | 453-464 | 2310 | 102 | 278 | 4 | 0 | matches |
| Q64 | iceblood | 1162 | 0 | 1162-1195 | 300 | 300-490 | 1181 | 567 | 435 | 56 | 1 | matches |
| Q64 | duckdb | 3360 | 1158 | 3360-3401 | 2328 | 2328-2389 | 4820 | 445 | 427 | 45 | 0 | matches |
| Q64 | clickhouse | 6966 | 1500 | 6966-6979 | 3217 | 3217-3314 | 8640 | 259 | 620 | 38 | 0 | matches |
| Q65 | iceblood | 1034 | 0 | 1034-1127 | 648 | 648-737 | 1048 | 167 | 140 | 7 | 0 | matches |
| Q65 | duckdb | 1868 | 357 | 1868-2071 | 1707 | 1707-1739 | 2489 | 197 | 140 | 14 | 0 | matches |
| Q65 | clickhouse | 2610 | 469 | 2610-2761 | 1489 | 1489-1616 | 3204 | 104 | 278 | 6 | 0 | matches |
| Q66 | iceblood | 399 | 0 | 399-442 | 112 | 112-166 | 410 | 145 | 105 | 13 | 1 | matches |
| Q66 | duckdb | 1167 | 536 | 1167-1267 | 781 | 781-784 | 1972 | 169 | 102 | 22 | 0 | matches |
| Q66 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 184. DB::Exception: Aggregate function sum(jan_sales) AS jan_sales is found inside another aggregate function in query. (ILLEGAL_AGGREGATION) |
| Q67 | iceblood | 990 | 0 | 990-1045 | 823 | 823-847 | 1004 | 202 | 162 | 7 | 0 | matches |
| Q67 | duckdb | 6758 | 358 | 6758-6771 | 6225 | 6225-6700 | 7456 | 225 | 163 | 12 | 0 | matches |
| Q67 | clickhouse | 14265 | 467 | 14265-14735 | 13313 | 13313-13801 | 15008 | 73 | 426 | 4 | 0 | matches |
| Q68 | iceblood | 749 | 0 | 749-759 | 193 | 193-421 | 761 | 345 | 291 | 12 | 6 | matches |
| Q68 | duckdb | 1700 | 535 | 1700-1716 | 1064 | 1064-1097 | 2504 | 362 | 292 | 19 | 0 | matches |
| Q68 | clickhouse | 2874 | 690 | 2874-2876 | 715 | 715-740 | 3722 | 122 | 585 | 7 | 0 | matches |
| Q69 | iceblood | 359 | 0 | 359-367 | 102 | 102-157 | 373 | 179 | 45 | 19 | 2 | matches |
| Q69 | duckdb | 1515 | 623 | 1515-1526 | 835 | 835-881 | 2414 | 172 | 42 | 23 | 0 | matches |
| Q69 | clickhouse | 2277 | 809 | 2277-2400 | 712 | 712-769 | 3217 | 130 | 235 | 9 | 0 | matches |
| Q70 | iceblood | 484 | 0 | 484-515 | 219 | 219-261 | 495 | 124 | 98 | 6 | 0 | matches |
| Q70 | duckdb | 1069 | 269 | 1069-1161 | 785 | 785-910 | 1606 | 156 | 98 | 12 | 0 | matches |
| Q70 | clickhouse | 1840 | 354 | 1840-1913 | 858 | 858-957 | 2299 | 102 | 176 | 6 | 0 | matches |
| Q71 | iceblood | 618 | 0 | 618-670 | 123 | 123-258 | 637 | 293 | 246 | 31 | 2 | matches |
| Q71 | duckdb | 1496 | 537 | 1496-1586 | 906 | 906-920 | 2298 | 245 | 235 | 20 | 0 | matches |
| Q71 | clickhouse | 1812 | 694 | 1812-1845 | 656 | 656-701 | 2626 | 173 | 410 | 9 | 4 | matches |
| Q72 | iceblood | 680 | 0 | 680-708 | 345 | 345-391 | 691 | 251 | 108 | 30 | 3 | matches |
| Q72 | duckdb | 2490 | 801 | 2490-2501 | 1757 | 1757-1874 | 3544 | 216 | 154 | 29 | 0 | matches |
| Q72 | clickhouse | 38974 | 1041 | 38974-49644 | 40729 | 40729-50069 | 40164 | 127 | 222 | 11 | 0 | matches |
| Q73 | iceblood | 283 | 0 | 283-299 | 78 | 78-151 | 294 | 200 | 50 | 9 | 0 | matches |
| Q73 | duckdb | 1103 | 446 | 1103-1136 | 601 | 601-692 | 1828 | 233 | 51 | 15 | 0 | matches |
| Q73 | clickhouse | 1527 | 585 | 1527-1540 | 488 | 488-525 | 2241 | 83 | 237 | 5 | 0 | matches |
| Q74 | iceblood | 666 | 0 | 666-692 | 297 | 297-436 | 680 | 218 | 135 | 6 | 0 | matches |
| Q74 | duckdb | 1956 | 360 | 1956-1990 | 1648 | 1648-1703 | 2584 | 199 | 135 | 14 | 0 | matches |
| Q74 | clickhouse | 3774 | 469 | 3774-3806 | 1940 | 1940-2123 | 4362 | 141 | 335 | 24 | 0 | matches |
| Q75 | iceblood | 1360 | 0 | 1360-1400 | 577 | 577-766 | 1373 | 468 | 325 | 29 | 1 | matches |
| Q75 | duckdb | 2906 | 731 | 2906-2970 | 1952 | 1952-2014 | 3944 | 374 | 315 | 28 | 0 | matches |
| Q75 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 43. DB::Exception: Illegal type Variant(Decimal(9, 2), Float64) of argument for aggregate function SUM: the alternatives of the Variant don't have a common supertype that can be inside Nullable. If it is the inferred common type of if/multiIf/coalesce/ifNull/array/map over numeric arguments, enable setting 'allow_lossy_numeric_supertype' to use a numeric supertype instead. (ILLEGAL_TYPE_OF_ARGUMENT) |
| Q76 | iceblood | 801 | 0 | 801-850 | 237 | 237-442 | 814 | 411 | 284 | 0 | 1 | matches |
| Q76 | duckdb | 1754 | 535 | 1754-1763 | 1035 | 1035-1098 | 2617 | 369 | 284 | 19 | 0 | matches |
| Q76 | clickhouse | 2114 | 700 | 2114-2172 | 840 | 840-842 | 2958 | 186 | 564 | 9 | 0 | matches |
| Q77 | iceblood | 663 | 0 | 663-728 | 171 | 171-363 | 675 | 335 | 276 | 23 | 0 | matches |
| Q77 | duckdb | 2165 | 804 | 2165-2295 | 1311 | 1311-1330 | 3285 | 392 | 308 | 34 | 0 | matches |
| Q77 | clickhouse | 2826 | 1049 | 2826-2955 | 868 | 868-986 | 4026 | 272 | 550 | 16 | 0 | matches |
| Q78 | iceblood | 2301 | 0 | 2301-2356 | 1680 | 1680-1838 | 2319 | 453 | 362 | 0 | 2 | matches |
| Q78 | duckdb | 3617 | 627 | 3617-3721 | 2666 | 2666-3105 | 4569 | 369 | 372 | 23 | 0 | matches |
| Q78 | clickhouse | 6723 | 810 | 6723-6789 | 3267 | 3267-3487 | 7723 | 157 | 724 | 9 | 0 | row 14 column 4 is 2.12, not 2.13 |
| Q79 | iceblood | 599 | 0 | 599-610 | 208 | 208-413 | 610 | 314 | 182 | 8 | 0 | matches |
| Q79 | duckdb | 1407 | 443 | 1407-1420 | 950 | 950-1015 | 2138 | 262 | 180 | 15 | 0 | matches |
| Q79 | clickhouse | 2061 | 574 | 2061-2091 | 652 | 652-709 | 2792 | 120 | 388 | 5 | 0 | matches |
| Q80 | iceblood | 1175 | 0 | 1175-1255 | 290 | 290-496 | 1193 | 631 | 493 | 0 | 8 | matches |
| Q80 | duckdb | 2657 | 1063 | 2657-2681 | 1786 | 1786-1787 | 4023 | 516 | 475 | 42 | 0 | matches |
| Q80 | clickhouse | 3846 | 1387 | 3846-3878 | 1326 | 1326-1367 | 5423 | 269 | 811 | 18 | 2 | matches |
| Q81 | iceblood | 234 | 0 | 234-272 | 82 | 82-119 | 245 | 51 | 17 | 12 | 2 | matches |
| Q81 | duckdb | 854 | 357 | 854-882 | 508 | 508-567 | 1488 | 58 | 22 | 13 | 0 | matches |
| Q81 | clickhouse | 1313 | 467 | 1313-1419 | 577 | 577-614 | 1892 | 49 | 38 | 8 | 0 | matches |
| Q82 | iceblood | 328 | 0 | 328-349 | 43 | 43-82 | 339 | 111 | 90 | 7 | 0 | matches |
| Q82 | duckdb | 849 | 357 | 849-884 | 406 | 406-406 | 1481 | 127 | 91 | 12 | 0 | matches |
| Q82 | clickhouse | 1386 | 467 | 1386-1419 | 413 | 413-417 | 1950 | 75 | 135 | 4 | 0 | matches |
| Q83 | iceblood | 182 | 0 | 182-188 | 48 | 48-59 | 194 | 67 | 26 | 9 | 0 | matches |
| Q83 | duckdb | 1036 | 446 | 1036-1062 | 671 | 671-673 | 1743 | 90 | 25 | 25 | 0 | matches |
| Q83 | clickhouse | 1387 | 583 | 1387-1432 | 523 | 523-566 | 2087 | 70 | 53 | 15 | 0 | matches |
| Q84 | iceblood | 223 | 0 | 223-234 | 38 | 38-76 | 235 | 69 | 19 | 12 | 0 | matches |
| Q84 | duckdb | 1035 | 535 | 1035-1063 | 554 | 554-570 | 1850 | 74 | 18 | 18 | 0 | matches |
| Q84 | clickhouse | 1099 | 695 | 1099-1175 | 277 | 277-316 | 1914 | 62 | 29 | 6 | 0 | matches |
| Q85 | iceblood | 405 | 0 | 405-411 | 113 | 113-167 | 416 | 145 | 87 | 12 | 1 | matches |
| Q85 | duckdb | 1339 | 623 | 1339-1352 | 829 | 829-870 | 2241 | 146 | 87 | 22 | 0 | matches |
| Q85 | clickhouse | 2454 | 807 | 2454-2523 | 732 | 732-753 | 3377 | 91 | 205 | 8 | 0 | matches |
| Q86 | iceblood | 224 | 0 | 224-235 | 42 | 42-74 | 238 | 66 | 41 | 4 | 0 | matches |
| Q86 | duckdb | 653 | 270 | 653-668 | 348 | 348-363 | 1189 | 71 | 41 | 9 | 0 | matches |
| Q86 | clickhouse | 782 | 357 | 782-876 | 243 | 243-298 | 1233 | 46 | 79 | 3 | 0 | matches |
| Q87 | iceblood | 655 | 0 | 655-680 | 440 | 440-448 | 668 | 164 | 42 | 17 | 1 | matches |
| Q87 | duckdb | 1789 | 448 | 1789-1799 | 1367 | 1367-1371 | 2508 | 157 | 41 | 19 | 0 | matches |
| Q87 | clickhouse | 2310 | 584 | 2310-2492 | 1238 | 1238-1316 | 3028 | 112 | 242 | 9 | 0 | matches |
| Q88 | iceblood | 230 | 0 | 230-240 | 79 | 79-106 | 250 | 139 | 25 | 8 | 0 | matches |
| Q88 | duckdb | 2715 | 356 | 2715-2727 | 2314 | 2314-2391 | 3320 | 191 | 25 | 40 | 0 | matches |
| Q88 | clickhouse | 3234 | 463 | 3234-3364 | 2479 | 2479-2596 | 3816 | 100 | 180 | 32 | 0 | matches |
| Q89 | iceblood | 408 | 0 | 408-478 | 119 | 119-129 | 424 | 188 | 136 | 11 | 0 | matches |
| Q89 | duckdb | 985 | 356 | 985-991 | 564 | 564-572 | 1613 | 195 | 137 | 12 | 0 | matches |
| Q89 | clickhouse | 1801 | 464 | 1801-1802 | 602 | 602-651 | 2376 | 102 | 278 | 4 | 0 | matches |
| Q90 | iceblood | 134 | 0 | 134-136 | 23 | 23-29 | 142 | 58 | 12 | 8 | 0 | matches |
| Q90 | duckdb | 748 | 355 | 748-769 | 457 | 457-463 | 1326 | 78 | 12 | 16 | 0 | matches |
| Q90 | clickhouse | 776 | 459 | 776-782 | 327 | 327-328 | 1325 | 57 | 39 | 8 | 0 | matches |
| Q91 | iceblood | 197 | 0 | 197-209 | 30 | 30-74 | 206 | 73 | 18 | 16 | 0 | matches |
| Q91 | duckdb | 1094 | 621 | 1094-1120 | 562 | 562-569 | 1960 | 84 | 16 | 21 | 0 | matches |
| Q91 | clickhouse | 1179 | 806 | 1179-1201 | 328 | 328-351 | 2110 | 72 | 32 | 7 | 0 | matches |
| Q92 | iceblood | 199 | 0 | 199-210 | 26 | 26-46 | 208 | 65 | 41 | 5 | 0 | matches |
| Q92 | duckdb | 703 | 271 | 703-720 | 371 | 371-399 | 1212 | 96 | 74 | 4 | 0 | matches |
| Q92 | clickhouse | 875 | 352 | 875-912 | 312 | 312-313 | 1337 | 48 | 79 | 5 | 0 | matches |
| Q93 | iceblood | 482 | 0 | 482-545 | 117 | 117-186 | 497 | 187 | 190 | 6 | 0 | matches |
| Q93 | duckdb | 1090 | 269 | 1090-1190 | 639 | 639-692 | 1644 | 165 | 190 | 9 | 0 | matches |
| Q93 | clickhouse | 2026 | 350 | 2026-2036 | 520 | 520-557 | 2503 | 71 | 424 | 3 | 0 | matches |
| Q94 | iceblood | 287 | 0 | 287-301 | 47 | 47-91 | 298 | 126 | 69 | 0 | 1 | matches |
| Q94 | duckdb | 981 | 447 | 981-1003 | 543 | 543-563 | 1665 | 132 | 68 | 16 | 0 | matches |
| Q94 | clickhouse | 1237 | 581 | 1237-1293 | 360 | 360-369 | 1928 | 76 | 136 | 6 | 0 | matches |
| Q95 | iceblood | 342 | 0 | 342-353 | 76 | 76-134 | 354 | 125 | 69 | 7 | 0 | matches |
| Q95 | duckdb | 2119 | 450 | 2119-2197 | 1726 | 1726-1732 | 2842 | 133 | 68 | 17 | 0 | matches |
| Q95 | clickhouse | 4040 | 581 | 4040-4054 | 2661 | 2661-2777 | 4762 | 86 | 133 | 9 | 0 | matches |
| Q96 | iceblood | 194 | 0 | 194-199 | 44 | 44-70 | 203 | 139 | 25 | 7 | 0 | matches |
| Q96 | duckdb | 806 | 360 | 806-815 | 418 | 418-440 | 1416 | 163 | 25 | 12 | 0 | matches |
| Q96 | clickhouse | 1117 | 470 | 1117-1196 | 309 | 309-325 | 1710 | 72 | 180 | 4 | 0 | matches |
| Q97 | iceblood | 719 | 0 | 719-783 | 505 | 505-561 | 731 | 142 | 111 | 19 | 5 | matches |
| Q97 | duckdb | 1346 | 269 | 1346-1376 | 935 | 935-1102 | 1889 | 156 | 115 | 10 | 0 | matches |
| Q97 | clickhouse | 2124 | 354 | 2124-2131 | 1278 | 1278-1362 | 2599 | 89 | 224 | 4 | 0 | matches |
| Q98 | iceblood | 513 | 0 | 513-531 | 147 | 147-265 | 577 | 190 | 162 | 0 | 1 | matches |
| Q98 | duckdb | 948 | 269 | 948-950 | 568 | 568-603 | 1518 | 185 | 162 | 9 | 0 | matches |
| Q98 | clickhouse | 1451 | 353 | 1451-1649 | 377 | 377-421 | 1975 | 93 | 242 | 3 | 0 | matches |
| Q99 | iceblood | 204 | 0 | 204-226 | 97 | 97-98 | 213 | 85 | 20 | 19 | 3 | matches |
| Q99 | duckdb | 843 | 448 | 843-853 | 495 | 495-554 | 1555 | 84 | 18 | 15 | 0 | matches |
| Q99 | clickhouse | 994 | 584 | 994-1087 | 416 | 416-453 | 1706 | 68 | 72 | 5 | 1 | matches |
