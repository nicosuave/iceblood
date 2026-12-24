# TPC-H SF10: file layouts

TPC-H over Snappy-compressed, dictionary-fallback and skewed variants of the `plain` layout, 2026-12-23.

## Results

| Layout | Difference from `plain` |
|---|---|
| `snappy` | Snappy instead of Zstd |
| `fallback` | Column chunks exceed the dictionary size limit and fall back to PLAIN encoding |
| `skewed` | Heavy hitters: ten customers hold 40% of orders and ten parts 40% of lineitems |

Geometric mean speedup of iceblood, and the number of queries (of 22) on which it is faster:

| Layout | DuckDB cold | DuckDB warm | ClickHouse cold | ClickHouse warm |
|---|---:|---:|---:|---:|
| `snappy` | 1.36x (21) | 1.90x (22) | 2.57x (22) | 1.97x (22) |
| `fallback` | 1.39x (22) | 1.78x (22) | 2.46x (22) | 1.82x (22) |
| `skewed` | 1.45x (20) | 1.85x (21) | 2.46x (22) | 1.85x (21) |

- **Regressions**: Q9 on `skewed`, warm vs. DuckDB (0.84x) and ClickHouse (0.80x) and cold vs. DuckDB (0.96x), since fixed (below). Q1 cold vs. DuckDB on `skewed` (0.96x) and `snappy` (0.98x).
- **Correctness**: all iceblood results match. ClickHouse Q8 differs on every layout (decimal division limited to scale 4).

### Q9 on `skewed` after #158

#158 parallelizes the probe output of heavy-hitter join keys across workers. At a81b905 (2 cold processes, 3 warm runs), iceblood is 1.5x and 1.4x
faster warm than DuckDB and ClickHouse:

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q9 | iceblood | 3769 | 0 | 3769-3939 | 2116 | 2012-2861 | 3825 | 461 | 675 | 3 | 0 | matches |
| Q9 | duckdb | 4447 | 532 | 4447-4726 | 3229 | 3069-3346 | 5302 | 508 | 675 | 18 | 0 | matches |
| Q9 | clickhouse | 5242 | 768 | 5242-5473 | 2923 | 2905-3183 | 6177 | 169 | 812 | 6 | 0 | matches |

## Setup

| Parameter | Value |
|---|---|
| Host | 4 cores, 16 GB; engine pinned to 3 cores, `s3sim` and nginx (TLS 1.3) on the fourth |
| Object store | Simulated S3 over HTTPS: 20 ms TTFB, 100 MB/s per connection, 600 MB/s aggregate |
| Versions | iceblood 2f7a2ad, DuckDB 2.0.1, ClickHouse 26.12.4 |
| Threads | iceblood 3, DuckDB and ClickHouse 12 |
| Data cache | iceblood and ClickHouse 4,000 MB; DuckDB default `memory_limit` (80% of RAM). No query's working set exceeds these |
| Runs per query | 1 cold process, 2 warm runs; median reported (lower of two) |

- Cold latency excludes DuckDB's and ClickHouse's `CREATE VIEW`/`CREATE TABLE` (**Opening**), which already fetch table metadata. This favors both.
- Differences under 10% are within noise.
- DuckDB is closer, and at SF1 faster, when scanning the Parquet files directly with metadata caching enabled: see [DuckDB scan configurations](conditions.md).
- Metric definitions and simulator limitations: [apps/bench](../../apps/bench/README.md). Reproduction: [tests/benchmark](../../tests/benchmark/README.md).

## snappy

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1395 | 0 | 1395-1395 | 656 | 656-698 | 1432 | 501 | 530 | 0 | 0 | matches |
| Q1 | duckdb | 1374 | 92 | 1374-1374 | 933 | 933-1128 | 1767 | 323 | 532 | 3 | 0 | matches |
| Q1 | clickhouse | 3443 | 128 | 3443-3443 | 1836 | 1836-1880 | 3730 | 83 | 650 | 1 | 0 | matches |
| Q2 | iceblood | 492 | 0 | 492-492 | 166 | 166-173 | 502 | 58 | 76 | 9 | 0 | matches |
| Q2 | duckdb | 1128 | 446 | 1128-1128 | 647 | 647-664 | 1823 | 117 | 75 | 19 | 0 | matches |
| Q2 | clickhouse | 1393 | 575 | 1393-1393 | 453 | 453-454 | 2077 | 68 | 107 | 9 | 0 | matches |
| Q3 | iceblood | 1632 | 0 | 1632-1632 | 774 | 774-827 | 1668 | 448 | 691 | 7 | 0 | matches |
| Q3 | duckdb | 1974 | 269 | 1974-1974 | 1146 | 1146-1168 | 2551 | 458 | 693 | 9 | 0 | matches |
| Q3 | clickhouse | 4566 | 352 | 4566-4566 | 1134 | 1134-1149 | 5083 | 213 | 997 | 3 | 0 | matches |
| Q4 | iceblood | 949 | 0 | 949-949 | 464 | 464-465 | 976 | 370 | 366 | 0 | 0 | matches |
| Q4 | duckdb | 1222 | 183 | 1222-1222 | 631 | 631-695 | 1660 | 262 | 368 | 6 | 0 | matches |
| Q4 | clickhouse | 2763 | 241 | 2763-2763 | 621 | 621-678 | 3125 | 185 | 569 | 2 | 0 | matches |
| Q5 | iceblood | 1750 | 0 | 1750-1750 | 859 | 859-912 | 1794 | 474 | 756 | 16 | 0 | matches |
| Q5 | duckdb | 2453 | 537 | 2453-2453 | 1388 | 1388-1398 | 3288 | 535 | 758 | 18 | 0 | matches |
| Q5 | clickhouse | 4931 | 696 | 4931-4931 | 1267 | 1267-1276 | 5784 | 241 | 1010 | 6 | 0 | matches |
| Q6 | iceblood | 979 | 0 | 979-979 | 287 | 287-328 | 1010 | 488 | 478 | 0 | 0 | matches |
| Q6 | duckdb | 1022 | 95 | 1022-1022 | 493 | 493-495 | 1356 | 323 | 480 | 3 | 0 | matches |
| Q6 | clickhouse | 2467 | 126 | 2467-2467 | 551 | 551-585 | 2724 | 83 | 650 | 1 | 0 | matches |
| Q7 | iceblood | 1937 | 0 | 1937-1937 | 790 | 790-871 | 1993 | 420 | 824 | 30 | 0 | matches |
| Q7 | duckdb | 2494 | 451 | 2494-2494 | 1333 | 1333-1372 | 3243 | 571 | 826 | 16 | 0 | matches |
| Q7 | clickhouse | 5218 | 592 | 5218-5218 | 1384 | 1384-1416 | 5982 | 218 | 1118 | 6 | 0 | matches |
| Q8 | iceblood | 2284 | 0 | 2284-2284 | 816 | 816-841 | 2333 | 612 | 1065 | 1 | 0 | matches |
| Q8 | duckdb | 3050 | 619 | 3050-3050 | 1671 | 1671-1730 | 3936 | 678 | 1066 | 22 | 0 | matches |
| Q8 | clickhouse | 5560 | 808 | 5560-5560 | 1233 | 1233-1240 | 6486 | 302 | 1278 | 8 | 0 | row 2 column 2 is 0.0394, not 0.03948968749183992 |
| Q9 | iceblood | 3140 | 0 | 3140-3140 | 1738 | 1738-1749 | 3225 | 496 | 1109 | 75 | 0 | matches |
| Q9 | duckdb | 3766 | 529 | 3766-3766 | 2729 | 2729-2819 | 4577 | 722 | 1110 | 18 | 0 | matches |
| Q9 | clickhouse | 6416 | 687 | 6416-6416 | 1777 | 1777-1997 | 7275 | 298 | 1294 | 6 | 0 | matches |
| Q10 | iceblood | 1698 | 0 | 1698-1698 | 847 | 847-862 | 1737 | 525 | 654 | 47 | 0 | matches |
| Q10 | duckdb | 2491 | 359 | 2491-2491 | 1412 | 1412-1468 | 3140 | 536 | 733 | 12 | 0 | matches |
| Q10 | clickhouse | 5148 | 466 | 5148-5148 | 1560 | 1560-1588 | 5751 | 218 | 948 | 4 | 0 | matches |
| Q11 | iceblood | 399 | 0 | 399-399 | 131 | 131-136 | 415 | 44 | 70 | 9 | 0 | matches |
| Q11 | duckdb | 807 | 267 | 807-807 | 434 | 434-460 | 1332 | 77 | 70 | 12 | 0 | matches |
| Q11 | clickhouse | 1008 | 348 | 1008-1008 | 392 | 392-511 | 1450 | 49 | 84 | 6 | 0 | matches |
| Q12 | iceblood | 1063 | 0 | 1063-1063 | 440 | 440-469 | 1095 | 427 | 457 | 0 | 0 | matches |
| Q12 | duckdb | 1306 | 179 | 1306-1306 | 746 | 746-865 | 1756 | 411 | 460 | 6 | 0 | matches |
| Q12 | clickhouse | 3162 | 238 | 3162-3162 | 1332 | 1332-1366 | 3549 | 185 | 675 | 2 | 0 | matches |
| Q13 | iceblood | 1529 | 0 | 1529-1529 | 975 | 975-977 | 1561 | 148 | 453 | 18 | 0 | matches |
| Q13 | duckdb | 2504 | 181 | 2504-2504 | 2037 | 2037-2231 | 2956 | 252 | 435 | 6 | 0 | matches |
| Q13 | clickhouse | 2680 | 238 | 2680-2680 | 1287 | 1287-1341 | 3057 | 97 | 454 | 2 | 0 | matches |
| Q14 | iceblood | 1565 | 0 | 1565-1565 | 410 | 410-428 | 1598 | 446 | 743 | 0 | 4 | matches |
| Q14 | duckdb | 1786 | 180 | 1786-1786 | 832 | 832-951 | 2280 | 463 | 743 | 6 | 0 | matches |
| Q14 | clickhouse | 4204 | 235 | 4204-4204 | 728 | 728-774 | 4568 | 157 | 1107 | 2 | 0 | matches |
| Q15 | iceblood | 1306 | 0 | 1306-1306 | 356 | 356-361 | 1338 | 466 | 593 | 10 | 0 | matches |
| Q15 | duckdb | 1346 | 185 | 1346-1346 | 667 | 667-741 | 1785 | 397 | 595 | 6 | 0 | matches |
| Q15 | clickhouse | 3537 | 234 | 3537-3537 | 1258 | 1258-1274 | 3911 | 94 | 785 | 3 | 0 | matches |
| Q16 | iceblood | 477 | 0 | 477-477 | 214 | 214-255 | 505 | 39 | 51 | 3 | 0 | matches |
| Q16 | duckdb | 891 | 354 | 891-891 | 574 | 574-607 | 1515 | 75 | 50 | 9 | 0 | matches |
| Q16 | clickhouse | 1084 | 463 | 1084-1084 | 405 | 405-443 | 1644 | 50 | 69 | 3 | 0 | matches |
| Q17 | iceblood | 1326 | 0 | 1326-1326 | 479 | 479-540 | 1355 | 380 | 666 | 0 | 0 | matches |
| Q17 | duckdb | 1923 | 179 | 1923-1923 | 1006 | 1006-1035 | 2392 | 410 | 668 | 7 | 0 | matches |
| Q17 | clickhouse | 4282 | 237 | 4282-4282 | 1430 | 1430-1453 | 4633 | 219 | 861 | 3 | 0 | matches |
| Q18 | iceblood | 2112 | 0 | 2112-2112 | 1463 | 1463-1564 | 2156 | 302 | 396 | 38 | 0 | matches |
| Q18 | duckdb | 2645 | 269 | 2645-2645 | 1977 | 1977-2001 | 3181 | 311 | 398 | 10 | 0 | matches |
| Q18 | clickhouse | 3911 | 353 | 3911-3911 | 1943 | 1943-2001 | 4416 | 186 | 600 | 4 | 0 | matches |
| Q19 | iceblood | 1548 | 0 | 1548-1548 | 465 | 465-490 | 1588 | 544 | 734 | 0 | 0 | matches |
| Q19 | duckdb | 1764 | 179 | 1764-1764 | 823 | 823-906 | 2188 | 559 | 738 | 6 | 0 | matches |
| Q19 | clickhouse | 4235 | 237 | 4235-4235 | 1325 | 1325-1357 | 4594 | 158 | 1033 | 2 | 0 | matches |
| Q20 | iceblood | 1634 | 0 | 1634-1634 | 429 | 429-501 | 1675 | 320 | 680 | 0 | 0 | matches |
| Q20 | duckdb | 2159 | 445 | 2159-2159 | 1077 | 1077-1104 | 2898 | 469 | 681 | 15 | 0 | matches |
| Q20 | clickhouse | 4616 | 579 | 4616-4616 | 1047 | 1047-1071 | 5341 | 256 | 879 | 5 | 0 | matches |
| Q21 | iceblood | 2156 | 0 | 2156-2156 | 1465 | 1465-1660 | 2183 | 317 | 498 | 0 | 0 | matches |
| Q21 | duckdb | 3387 | 358 | 3387-3387 | 2468 | 2468-2650 | 4015 | 406 | 500 | 14 | 0 | matches |
| Q21 | clickhouse | 6056 | 468 | 6056-6056 | 3145 | 3145-3316 | 6709 | 266 | 742 | 6 | 0 | matches |
| Q22 | iceblood | 662 | 0 | 662-662 | 319 | 319-328 | 678 | 58 | 108 | 0 | 0 | matches |
| Q22 | duckdb | 989 | 181 | 989-989 | 589 | 589-688 | 1455 | 86 | 106 | 7 | 0 | matches |
| Q22 | clickhouse | 1523 | 245 | 1523-1523 | 531 | 531-535 | 1898 | 56 | 188 | 3 | 0 | matches |

## fallback

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1321 | 0 | 1321-1321 | 764 | 764-932 | 1345 | 214 | 407 | 0 | 0 | matches |
| Q1 | duckdb | 1446 | 93 | 1446-1446 | 1195 | 1195-1311 | 1813 | 258 | 408 | 3 | 0 | matches |
| Q1 | clickhouse | 3319 | 129 | 3319-3319 | 1812 | 1812-1898 | 3593 | 78 | 483 | 1 | 0 | matches |
| Q2 | iceblood | 496 | 0 | 496-496 | 239 | 239-261 | 507 | 62 | 46 | 10 | 0 | matches |
| Q2 | duckdb | 1160 | 439 | 1160-1160 | 730 | 730-765 | 1809 | 94 | 45 | 19 | 0 | matches |
| Q2 | clickhouse | 1477 | 573 | 1477-1477 | 607 | 607-626 | 2141 | 66 | 85 | 9 | 0 | matches |
| Q3 | iceblood | 1401 | 0 | 1401-1401 | 762 | 762-819 | 1429 | 381 | 431 | 0 | 0 | matches |
| Q3 | duckdb | 1823 | 267 | 1823-1823 | 1269 | 1269-1287 | 2351 | 360 | 432 | 9 | 0 | matches |
| Q3 | clickhouse | 4541 | 353 | 4541-4541 | 1214 | 1214-1332 | 5041 | 177 | 746 | 3 | 0 | matches |
| Q4 | iceblood | 774 | 0 | 774-774 | 389 | 389-437 | 795 | 251 | 245 | 7 | 0 | matches |
| Q4 | duckdb | 1055 | 181 | 1055-1055 | 650 | 650-662 | 1501 | 241 | 247 | 6 | 0 | matches |
| Q4 | clickhouse | 2377 | 236 | 2377-2377 | 669 | 669-691 | 2727 | 179 | 424 | 2 | 0 | matches |
| Q5 | iceblood | 1985 | 0 | 1985-1985 | 941 | 941-982 | 2015 | 350 | 510 | 45 | 0 | matches |
| Q5 | duckdb | 2490 | 531 | 2490-2490 | 1706 | 1706-1931 | 3277 | 437 | 511 | 18 | 0 | matches |
| Q5 | clickhouse | 4545 | 692 | 4545-4545 | 1395 | 1395-1553 | 5373 | 145 | 935 | 6 | 0 | matches |
| Q6 | iceblood | 821 | 0 | 821-821 | 370 | 370-411 | 842 | 167 | 365 | 47 | 0 | matches |
| Q6 | duckdb | 866 | 95 | 866-866 | 583 | 583-588 | 1209 | 258 | 366 | 3 | 0 | matches |
| Q6 | clickhouse | 2060 | 122 | 2060-2060 | 655 | 655-675 | 2290 | 78 | 483 | 1 | 0 | matches |
| Q7 | iceblood | 2037 | 0 | 2037-2037 | 1081 | 1081-1094 | 2073 | 414 | 578 | 0 | 0 | matches |
| Q7 | duckdb | 2380 | 444 | 2380-2380 | 1610 | 1610-1710 | 3095 | 473 | 579 | 16 | 0 | matches |
| Q7 | clickhouse | 4443 | 569 | 4443-4443 | 1729 | 1729-1811 | 5153 | 137 | 982 | 6 | 0 | matches |
| Q8 | iceblood | 2009 | 0 | 2009-2009 | 1303 | 1303-1555 | 2048 | 484 | 720 | 1 | 0 | matches |
| Q8 | duckdb | 3485 | 617 | 3485-3485 | 2068 | 2068-2592 | 4352 | 513 | 720 | 22 | 0 | matches |
| Q8 | clickhouse | 5433 | 803 | 5433-5433 | 1655 | 1655-1932 | 6367 | 161 | 947 | 8 | 0 | row 2 column 2 is 0.0394, not 0.03948968749183992 |
| Q9 | iceblood | 3851 | 0 | 3851-3851 | 2288 | 2288-2546 | 3902 | 523 | 763 | 11 | 0 | matches |
| Q9 | duckdb | 3990 | 530 | 3990-3990 | 3913 | 3913-3933 | 4780 | 558 | 763 | 18 | 0 | matches |
| Q9 | clickhouse | 5724 | 699 | 5724-5724 | 2466 | 2466-2646 | 6589 | 171 | 921 | 6 | 0 | matches |
| Q10 | iceblood | 1592 | 0 | 1592-1592 | 906 | 906-941 | 1626 | 433 | 368 | 16 | 0 | matches |
| Q10 | duckdb | 2568 | 359 | 2568-2568 | 1670 | 1670-1755 | 3233 | 391 | 430 | 12 | 0 | matches |
| Q10 | clickhouse | 4875 | 471 | 4875-4875 | 1936 | 1936-2207 | 5509 | 190 | 687 | 4 | 0 | matches |
| Q11 | iceblood | 570 | 0 | 570-570 | 332 | 332-358 | 580 | 100 | 54 | 7 | 0 | matches |
| Q11 | duckdb | 957 | 273 | 957-957 | 641 | 641-692 | 1483 | 69 | 53 | 12 | 0 | matches |
| Q11 | clickhouse | 1116 | 365 | 1116-1116 | 635 | 635-693 | 1591 | 40 | 67 | 6 | 0 | matches |
| Q12 | iceblood | 961 | 0 | 961-961 | 413 | 413-468 | 984 | 350 | 336 | 0 | 0 | matches |
| Q12 | duckdb | 1178 | 180 | 1178-1178 | 678 | 678-767 | 1595 | 360 | 337 | 6 | 0 | matches |
| Q12 | clickhouse | 2975 | 239 | 2975-2975 | 1396 | 1396-1468 | 3315 | 179 | 526 | 2 | 0 | matches |
| Q13 | iceblood | 1432 | 0 | 1432-1432 | 1000 | 1000-1169 | 1462 | 191 | 271 | 0 | 0 | matches |
| Q13 | duckdb | 2740 | 181 | 2740-2740 | 2333 | 2333-2369 | 3214 | 174 | 268 | 6 | 0 | matches |
| Q13 | clickhouse | 2487 | 238 | 2487-2487 | 1559 | 1559-1609 | 2837 | 64 | 301 | 2 | 0 | matches |
| Q14 | iceblood | 1421 | 0 | 1421-1421 | 635 | 635-635 | 1458 | 333 | 538 | 6 | 0 | matches |
| Q14 | duckdb | 1574 | 180 | 1574-1574 | 1052 | 1052-1195 | 2038 | 335 | 531 | 6 | 0 | matches |
| Q14 | clickhouse | 3785 | 236 | 3785-3785 | 877 | 877-1018 | 4176 | 93 | 875 | 2 | 0 | matches |
| Q15 | iceblood | 1275 | 0 | 1275-1275 | 601 | 601-613 | 1300 | 254 | 490 | 0 | 0 | matches |
| Q15 | duckdb | 1291 | 177 | 1291-1291 | 1036 | 1036-1083 | 1719 | 332 | 493 | 6 | 0 | matches |
| Q15 | clickhouse | 3840 | 233 | 3840-3840 | 1793 | 1793-1935 | 4179 | 89 | 676 | 3 | 0 | matches |
| Q16 | iceblood | 399 | 0 | 399-399 | 236 | 236-257 | 430 | 31 | 20 | 6 | 0 | matches |
| Q16 | duckdb | 874 | 355 | 874-874 | 577 | 577-611 | 1498 | 51 | 20 | 9 | 0 | matches |
| Q16 | clickhouse | 984 | 465 | 984-984 | 428 | 428-457 | 1573 | 47 | 43 | 3 | 0 | matches |
| Q17 | iceblood | 1400 | 0 | 1400-1400 | 667 | 667-696 | 1424 | 242 | 459 | 0 | 0 | matches |
| Q17 | duckdb | 2136 | 180 | 2136-2136 | 1392 | 1392-1609 | 2568 | 279 | 460 | 7 | 0 | matches |
| Q17 | clickhouse | 4185 | 240 | 4185-4185 | 1954 | 1954-2095 | 4551 | 153 | 736 | 3 | 0 | matches |
| Q18 | iceblood | 1914 | 0 | 1914-1914 | 1236 | 1236-1460 | 1956 | 640 | 164 | 6 | 0 | matches |
| Q18 | duckdb | 2615 | 270 | 2615-2615 | 1706 | 1706-2070 | 3152 | 613 | 193 | 10 | 0 | matches |
| Q18 | clickhouse | 3280 | 348 | 3280-3280 | 1830 | 1830-1953 | 3797 | 176 | 381 | 4 | 0 | matches |
| Q19 | iceblood | 1246 | 0 | 1246-1246 | 732 | 732-763 | 1272 | 861 | 462 | 31 | 0 | matches |
| Q19 | duckdb | 1594 | 182 | 1594-1594 | 1252 | 1252-1381 | 2027 | 397 | 526 | 6 | 0 | matches |
| Q19 | clickhouse | 3872 | 238 | 3872-3872 | 1504 | 1504-1839 | 4225 | 152 | 863 | 2 | 0 | matches |
| Q20 | iceblood | 2005 | 0 | 2005-2005 | 1179 | 1179-1265 | 2046 | 348 | 566 | 4 | 0 | matches |
| Q20 | duckdb | 2283 | 445 | 2283-2283 | 1565 | 1565-1771 | 2964 | 390 | 568 | 15 | 0 | matches |
| Q20 | clickhouse | 4207 | 578 | 4207-4207 | 1525 | 1525-1639 | 4923 | 189 | 730 | 5 | 0 | matches |
| Q21 | iceblood | 2814 | 0 | 2814-2814 | 2016 | 2016-2164 | 2846 | 306 | 389 | 7 | 0 | matches |
| Q21 | duckdb | 4228 | 361 | 4228-4228 | 3369 | 3369-3542 | 4870 | 385 | 391 | 14 | 0 | matches |
| Q21 | clickhouse | 6855 | 467 | 6855-6855 | 3525 | 3525-3734 | 7506 | 185 | 812 | 6 | 0 | matches |
| Q22 | iceblood | 598 | 0 | 598-598 | 289 | 289-293 | 609 | 47 | 70 | 4 | 0 | matches |
| Q22 | duckdb | 875 | 180 | 875-875 | 571 | 571-576 | 1312 | 64 | 69 | 7 | 0 | matches |
| Q22 | clickhouse | 1258 | 236 | 1258-1258 | 494 | 494-497 | 1601 | 40 | 108 | 3 | 0 | matches |

## skewed

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1422 | 0 | 1422-1422 | 646 | 646-743 | 1445 | 146 | 413 | 70 | 0 | matches |
| Q1 | duckdb | 1371 | 92 | 1371-1371 | 1126 | 1126-1204 | 1723 | 259 | 414 | 3 | 0 | matches |
| Q1 | clickhouse | 2854 | 122 | 2854-2854 | 1628 | 1628-1738 | 3079 | 78 | 514 | 1 | 0 | matches |
| Q2 | iceblood | 420 | 0 | 420-420 | 164 | 164-182 | 430 | 56 | 51 | 10 | 0 | matches |
| Q2 | duckdb | 1101 | 440 | 1101-1101 | 626 | 626-633 | 1764 | 105 | 50 | 19 | 0 | matches |
| Q2 | clickhouse | 1372 | 577 | 1372-1372 | 477 | 477-477 | 2057 | 67 | 87 | 9 | 0 | matches |
| Q3 | iceblood | 1377 | 0 | 1377-1377 | 801 | 801-839 | 1409 | 372 | 419 | 5 | 0 | matches |
| Q3 | duckdb | 1842 | 267 | 1842-1842 | 1225 | 1225-1269 | 2373 | 345 | 421 | 9 | 0 | matches |
| Q3 | clickhouse | 3786 | 351 | 3786-3786 | 1178 | 1178-1270 | 4253 | 177 | 710 | 3 | 0 | matches |
| Q4 | iceblood | 847 | 0 | 847-847 | 469 | 469-504 | 869 | 262 | 243 | 16 | 0 | matches |
| Q4 | duckdb | 1049 | 178 | 1049-1049 | 707 | 707-728 | 1483 | 241 | 244 | 6 | 0 | matches |
| Q4 | clickhouse | 2382 | 236 | 2382-2382 | 632 | 632-636 | 2751 | 179 | 409 | 2 | 0 | matches |
| Q5 | iceblood | 1513 | 0 | 1513-1513 | 892 | 892-1077 | 1545 | 369 | 447 | 16 | 0 | matches |
| Q5 | duckdb | 2416 | 536 | 2416-2416 | 1784 | 1784-1863 | 3205 | 362 | 448 | 18 | 0 | matches |
| Q5 | clickhouse | 4337 | 688 | 4337-4337 | 1383 | 1383-1515 | 5186 | 145 | 809 | 6 | 0 | matches |
| Q6 | iceblood | 908 | 0 | 908-908 | 402 | 402-554 | 931 | 190 | 374 | 0 | 0 | matches |
| Q6 | duckdb | 999 | 95 | 999-999 | 585 | 585-760 | 1365 | 259 | 375 | 3 | 0 | matches |
| Q6 | clickhouse | 2166 | 121 | 2166-2166 | 591 | 591-694 | 2414 | 78 | 514 | 1 | 0 | matches |
| Q7 | iceblood | 1815 | 0 | 1815-1815 | 1061 | 1061-1240 | 1854 | 364 | 515 | 30 | 0 | matches |
| Q7 | duckdb | 2440 | 447 | 2440-2440 | 1878 | 1878-1969 | 3197 | 398 | 516 | 16 | 0 | matches |
| Q7 | clickhouse | 4460 | 583 | 4460-4460 | 1857 | 1857-1895 | 5204 | 137 | 853 | 6 | 0 | matches |
| Q8 | iceblood | 1923 | 0 | 1923-1923 | 1160 | 1160-1258 | 1962 | 438 | 608 | 5 | 0 | matches |
| Q8 | duckdb | 3152 | 628 | 3152-3152 | 2072 | 2072-2386 | 4108 | 442 | 609 | 22 | 0 | matches |
| Q8 | clickhouse | 4708 | 810 | 4708-4708 | 1785 | 1785-1892 | 5672 | 161 | 819 | 8 | 0 | row 1 column 2 is 0.0375, not 0.037569070241181966 |
| Q9 | iceblood | 5426 | 0 | 5426-5426 | 4419 | 4419-4882 | 5477 | 445 | 675 | 0 | 0 | matches |
| Q9 | duckdb | 5234 | 535 | 5234-5234 | 3720 | 3720-4054 | 6087 | 508 | 675 | 18 | 0 | matches |
| Q9 | clickhouse | 5611 | 692 | 5611-5611 | 3547 | 3547-3799 | 6476 | 169 | 812 | 6 | 0 | matches |
| Q10 | iceblood | 1586 | 0 | 1586-1586 | 890 | 890-924 | 1616 | 395 | 357 | 8 | 0 | matches |
| Q10 | duckdb | 2521 | 357 | 2521-2521 | 1835 | 1835-1871 | 3173 | 416 | 417 | 12 | 0 | matches |
| Q10 | clickhouse | 4419 | 464 | 4419-4419 | 2043 | 2043-2177 | 5023 | 189 | 643 | 4 | 0 | matches |
| Q11 | iceblood | 375 | 0 | 375-375 | 157 | 157-158 | 387 | 45 | 54 | 6 | 0 | matches |
| Q11 | duckdb | 800 | 268 | 800-800 | 452 | 452-477 | 1307 | 76 | 54 | 12 | 0 | matches |
| Q11 | clickhouse | 973 | 357 | 973-973 | 436 | 436-465 | 1436 | 42 | 69 | 6 | 0 | matches |
| Q12 | iceblood | 933 | 0 | 933-933 | 486 | 486-501 | 958 | 313 | 333 | 25 | 0 | matches |
| Q12 | duckdb | 1241 | 182 | 1241-1241 | 749 | 749-750 | 1701 | 400 | 334 | 6 | 0 | matches |
| Q12 | clickhouse | 2872 | 235 | 2872-2872 | 1426 | 1426-1467 | 3218 | 179 | 490 | 2 | 0 | matches |
| Q13 | iceblood | 1454 | 0 | 1454-1454 | 1109 | 1109-1208 | 1480 | 110 | 251 | 5 | 0 | matches |
| Q13 | duckdb | 2614 | 181 | 2614-2614 | 2133 | 2133-2179 | 3071 | 159 | 250 | 6 | 0 | matches |
| Q13 | clickhouse | 2306 | 236 | 2306-2306 | 1321 | 1321-1415 | 2657 | 52 | 271 | 2 | 0 | matches |
| Q14 | iceblood | 1418 | 0 | 1418-1418 | 588 | 588-671 | 1453 | 359 | 489 | 0 | 2 | matches |
| Q14 | duckdb | 1679 | 181 | 1679-1679 | 1152 | 1152-1195 | 2146 | 335 | 491 | 6 | 0 | matches |
| Q14 | clickhouse | 3471 | 235 | 3471-3471 | 856 | 856-939 | 3853 | 93 | 786 | 2 | 0 | matches |
| Q15 | iceblood | 1307 | 0 | 1307-1307 | 567 | 567-590 | 1338 | 376 | 451 | 0 | 0 | matches |
| Q15 | duckdb | 1322 | 181 | 1322-1322 | 907 | 907-981 | 1789 | 272 | 450 | 6 | 0 | matches |
| Q15 | clickhouse | 3562 | 237 | 3562-3562 | 1700 | 1700-1768 | 3930 | 89 | 649 | 3 | 0 | matches |
| Q16 | iceblood | 409 | 0 | 409-409 | 244 | 244-248 | 435 | 31 | 29 | 6 | 0 | matches |
| Q16 | duckdb | 856 | 352 | 856-856 | 576 | 576-610 | 1482 | 62 | 28 | 9 | 0 | matches |
| Q16 | clickhouse | 1056 | 457 | 1056-1056 | 439 | 439-444 | 1610 | 48 | 52 | 3 | 0 | matches |
| Q17 | iceblood | 1140 | 0 | 1140-1140 | 627 | 627-628 | 1164 | 236 | 419 | 44 | 0 | matches |
| Q17 | duckdb | 1897 | 179 | 1897-1897 | 1611 | 1611-1665 | 2369 | 341 | 420 | 7 | 0 | matches |
| Q17 | clickhouse | 3854 | 235 | 3854-3854 | 1716 | 1716-1770 | 4207 | 153 | 634 | 3 | 0 | matches |
| Q18 | iceblood | 1964 | 0 | 1964-1964 | 1435 | 1435-1437 | 1996 | 239 | 196 | 29 | 0 | matches |
| Q18 | duckdb | 2510 | 267 | 2510-2510 | 2127 | 2127-2160 | 3046 | 239 | 197 | 10 | 0 | matches |
| Q18 | clickhouse | 3336 | 343 | 3336-3336 | 2061 | 2061-2221 | 3839 | 176 | 353 | 4 | 0 | matches |
| Q19 | iceblood | 1324 | 0 | 1324-1324 | 677 | 677-826 | 1359 | 355 | 481 | 14 | 0 | matches |
| Q19 | duckdb | 1714 | 180 | 1714-1714 | 1166 | 1166-1205 | 2186 | 442 | 485 | 6 | 0 | matches |
| Q19 | clickhouse | 4244 | 234 | 4244-4244 | 1460 | 1460-1543 | 4619 | 152 | 749 | 2 | 0 | matches |
| Q20 | iceblood | 1357 | 0 | 1357-1357 | 521 | 521-529 | 1380 | 258 | 471 | 11 | 0 | matches |
| Q20 | duckdb | 1983 | 443 | 1983-1983 | 1189 | 1189-1261 | 2680 | 398 | 471 | 15 | 0 | matches |
| Q20 | clickhouse | 4146 | 577 | 4146-4146 | 1122 | 1122-1190 | 4841 | 188 | 625 | 5 | 0 | matches |
| Q21 | iceblood | 2144 | 0 | 2144-2144 | 1568 | 1568-1585 | 2187 | 266 | 335 | 13 | 0 | matches |
| Q21 | duckdb | 3651 | 355 | 3651-3651 | 3111 | 3111-3174 | 4323 | 325 | 337 | 14 | 0 | matches |
| Q21 | clickhouse | 5544 | 462 | 5544-5544 | 3534 | 3534-3634 | 6168 | 185 | 661 | 6 | 0 | matches |
| Q22 | iceblood | 594 | 0 | 594-594 | 307 | 307-338 | 604 | 40 | 53 | 4 | 0 | matches |
| Q22 | duckdb | 911 | 179 | 911-911 | 523 | 523-569 | 1356 | 64 | 52 | 7 | 0 | matches |
| Q22 | clickhouse | 1217 | 237 | 1217-1217 | 470 | 470-527 | 1582 | 40 | 88 | 3 | 0 | matches |
