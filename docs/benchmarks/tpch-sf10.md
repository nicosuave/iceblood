# TPC-H at scale factor 10

Simulated S3 store over HTTPS on one small machine (4 cores, 16 GB), 2026-12-23. iceblood main at 2f7a2ad,
DuckDB 2.0.1, ClickHouse 26.12.4. Every engine ran the same SQL over the same Iceberg tables: plain layout,
scale factor 10.

- Engines are pinned to three cores; the store and its TLS server run on the fourth. iceblood has 3 threads,
  the others 12.
- The store takes 20 ms to the first byte and sends 100 MB/s per connection, 600 MB/s in all.
- iceblood and ClickHouse may each keep 4,000 MB of file contents. DuckDB can't limit that alone and kept its
  default memory limit, 80% of the machine's. No query reads as much as any of these.
- Two cold processes and three warm runs for each query. Times are medians; the median of two is the lower one.
- Cold leaves out the statements that name each table in DuckDB and ClickHouse (Opening), though they already
  fetch its metadata. That favours those two.

DuckDB is much closer when it is handed the Parquet files instead: [what the comparison depends on](conditions.md).
[apps/bench](../../apps/bench/README.md) says what the columns mean and what this setup can't show. Treat gaps under
10% as noise. How to run it again: [tests/benchmark](../../tests/benchmark/README.md).

| iceblood against | Cold | Warm |
|---|---|---|
| DuckDB | 1.4x faster, ahead on 22 of 22 | 1.9x faster, ahead on 22 of 22 |
| ClickHouse | 2.6x faster, ahead on 22 of 22 | 2.0x faster, ahead on 22 of 22 |

Speeds are geometric means. The thinnest leads are Q15 (1.09) and Q6 (1.12) over DuckDB cold, and Q9 (1.18) over
ClickHouse warm. iceblood reads the same bytes as DuckDB, within 3%, and sends about twice as many requests as
ClickHouse, which reads half as much again. All answers match DuckDB's own tables, except ClickHouse's Q8, whose
decimal division keeps four digits.

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 1195 | 0 | 1195-1244 | 955 | 920-994 | 1216 | 179 | 413 | 21 | 0 | matches |
| Q1 | duckdb | 1612 | 92 | 1612-1621 | 1322 | 1192-1349 | 1955 | 259 | 414 | 3 | 0 | matches |
| Q1 | clickhouse | 2874 | 126 | 2874-2898 | 1984 | 1920-2016 | 3125 | 78 | 489 | 1 | 0 | matches |
| Q2 | iceblood | 475 | 0 | 475-497 | 179 | 175-182 | 487 | 56 | 50 | 10 | 0 | matches |
| Q2 | duckdb | 1112 | 447 | 1112-1132 | 647 | 631-653 | 1797 | 105 | 50 | 19 | 0 | matches |
| Q2 | clickhouse | 1439 | 576 | 1439-1451 | 505 | 487-513 | 2113 | 65 | 91 | 9 | 0 | matches |
| Q3 | iceblood | 1404 | 0 | 1404-1442 | 849 | 833-882 | 1435 | 418 | 436 | 0 | 0 | matches |
| Q3 | duckdb | 1851 | 267 | 1851-1914 | 1392 | 1291-1403 | 2356 | 359 | 438 | 9 | 0 | matches |
| Q3 | clickhouse | 3800 | 349 | 3800-3825 | 1344 | 1284-1418 | 4262 | 177 | 734 | 3 | 0 | matches |
| Q4 | iceblood | 789 | 0 | 789-807 | 438 | 407-458 | 803 | 216 | 242 | 9 | 0 | matches |
| Q4 | duckdb | 1025 | 180 | 1025-1103 | 701 | 620-758 | 1446 | 241 | 244 | 6 | 0 | matches |
| Q4 | clickhouse | 2421 | 234 | 2421-2555 | 694 | 654-701 | 2774 | 179 | 417 | 2 | 0 | matches |
| Q5 | iceblood | 1627 | 0 | 1627-1643 | 974 | 954-1043 | 1659 | 413 | 490 | 4 | 0 | matches |
| Q5 | duckdb | 2290 | 533 | 2290-2390 | 1666 | 1503-1742 | 3071 | 436 | 493 | 18 | 0 | matches |
| Q5 | clickhouse | 4427 | 691 | 4427-4712 | 1454 | 1443-1487 | 5240 | 145 | 913 | 6 | 0 | matches |
| Q6 | iceblood | 871 | 0 | 871-908 | 382 | 347-421 | 908 | 308 | 373 | 0 | 0 | matches |
| Q6 | duckdb | 977 | 92 | 977-1066 | 587 | 520-609 | 1345 | 259 | 375 | 3 | 0 | matches |
| Q6 | clickhouse | 2052 | 125 | 2052-2200 | 575 | 569-676 | 2288 | 78 | 489 | 1 | 0 | matches |
| Q7 | iceblood | 1597 | 0 | 1597-1658 | 885 | 868-896 | 1621 | 454 | 558 | 0 | 0 | matches |
| Q7 | duckdb | 2401 | 444 | 2401-2459 | 1866 | 1783-1935 | 3109 | 472 | 561 | 16 | 0 | matches |
| Q7 | clickhouse | 4594 | 579 | 4594-4651 | 1797 | 1796-1915 | 5321 | 137 | 962 | 6 | 0 | matches |
| Q8 | iceblood | 1970 | 0 | 1970-2029 | 1066 | 971-1072 | 2005 | 433 | 700 | 56 | 0 | matches |
| Q8 | duckdb | 2787 | 621 | 2787-3168 | 2051 | 1885-2181 | 3702 | 456 | 702 | 22 | 0 | matches |
| Q8 | clickhouse | 4827 | 804 | 4827-4964 | 1579 | 1545-1654 | 5775 | 161 | 925 | 8 | 0 | row 2 column 2 is 0.0394, not 0.03948968749183992 |
| Q9 | iceblood | 2802 | 0 | 2802-3045 | 1867 | 1843-1966 | 2842 | 390 | 749 | 25 | 0 | matches |
| Q9 | duckdb | 3723 | 523 | 3723-3775 | 2727 | 2644-3083 | 4528 | 507 | 751 | 18 | 0 | matches |
| Q9 | clickhouse | 5038 | 678 | 5038-5124 | 2203 | 2112-2253 | 5855 | 170 | 901 | 6 | 0 | matches |
| Q10 | iceblood | 1364 | 0 | 1364-1446 | 900 | 889-1040 | 1395 | 441 | 383 | 0 | 0 | matches |
| Q10 | duckdb | 2252 | 351 | 2252-2496 | 1821 | 1776-1976 | 2852 | 430 | 435 | 12 | 0 | matches |
| Q10 | clickhouse | 4517 | 454 | 4517-4551 | 1724 | 1683-1821 | 5091 | 190 | 694 | 4 | 0 | matches |
| Q11 | iceblood | 395 | 0 | 395-398 | 156 | 154-156 | 408 | 43 | 53 | 6 | 0 | matches |
| Q11 | duckdb | 771 | 264 | 771-775 | 454 | 395-456 | 1291 | 76 | 54 | 12 | 0 | matches |
| Q11 | clickhouse | 953 | 342 | 953-974 | 407 | 387-441 | 1392 | 42 | 69 | 6 | 0 | matches |
| Q12 | iceblood | 930 | 0 | 930-982 | 393 | 373-440 | 957 | 310 | 333 | 10 | 0 | matches |
| Q12 | duckdb | 1206 | 176 | 1206-1208 | 631 | 600-662 | 1628 | 400 | 334 | 6 | 0 | matches |
| Q12 | clickhouse | 2724 | 229 | 2724-2862 | 1418 | 1346-1534 | 3063 | 179 | 531 | 2 | 0 | matches |
| Q13 | iceblood | 1270 | 0 | 1270-1329 | 808 | 800-997 | 1291 | 170 | 275 | 19 | 0 | matches |
| Q13 | duckdb | 2289 | 176 | 2289-2339 | 1843 | 1814-2290 | 2711 | 173 | 267 | 6 | 0 | matches |
| Q13 | clickhouse | 2139 | 231 | 2139-2252 | 1175 | 1153-1175 | 2468 | 52 | 289 | 2 | 0 | matches |
| Q14 | iceblood | 1294 | 0 | 1294-1466 | 508 | 503-618 | 1318 | 547 | 544 | 8 | 0 | matches |
| Q14 | duckdb | 1552 | 177 | 1552-1622 | 936 | 887-972 | 1969 | 335 | 540 | 6 | 0 | matches |
| Q14 | clickhouse | 3265 | 229 | 3265-3475 | 893 | 776-906 | 3593 | 93 | 864 | 2 | 0 | matches |
| Q15 | iceblood | 1038 | 0 | 1038-1170 | 471 | 398-544 | 1058 | 517 | 476 | 0 | 0 | matches |
| Q15 | duckdb | 1127 | 176 | 1127-1162 | 806 | 713-848 | 1515 | 332 | 477 | 6 | 0 | matches |
| Q15 | clickhouse | 3207 | 230 | 3207-3227 | 1356 | 1240-1456 | 3528 | 89 | 657 | 3 | 0 | matches |
| Q16 | iceblood | 383 | 0 | 383-405 | 217 | 215-254 | 409 | 32 | 28 | 6 | 0 | matches |
| Q16 | duckdb | 766 | 348 | 766-836 | 505 | 502-521 | 1348 | 63 | 28 | 9 | 0 | matches |
| Q16 | clickhouse | 1017 | 450 | 1017-1090 | 433 | 427-451 | 1554 | 47 | 56 | 3 | 0 | matches |
| Q17 | iceblood | 1204 | 0 | 1204-1233 | 539 | 530-540 | 1223 | 243 | 467 | 11 | 0 | matches |
| Q17 | duckdb | 1841 | 175 | 1841-2053 | 1151 | 1142-1238 | 2256 | 341 | 469 | 7 | 0 | matches |
| Q17 | clickhouse | 4026 | 231 | 4026-4027 | 1734 | 1697-1763 | 4353 | 153 | 724 | 3 | 0 | matches |
| Q18 | iceblood | 1739 | 0 | 1739-1907 | 1312 | 1265-1506 | 1760 | 281 | 213 | 6 | 0 | matches |
| Q18 | duckdb | 2171 | 263 | 2171-2232 | 1716 | 1675-1728 | 2682 | 253 | 215 | 10 | 0 | matches |
| Q18 | clickhouse | 2883 | 344 | 2883-2956 | 1778 | 1777-1951 | 3379 | 176 | 372 | 4 | 0 | matches |
| Q19 | iceblood | 1288 | 0 | 1288-1339 | 612 | 548-652 | 1315 | 356 | 532 | 8 | 0 | matches |
| Q19 | duckdb | 1535 | 176 | 1535-1959 | 1056 | 1002-1133 | 1964 | 441 | 534 | 6 | 0 | matches |
| Q19 | clickhouse | 4209 | 230 | 4209-4398 | 1279 | 1229-1371 | 4542 | 152 | 855 | 2 | 0 | matches |
| Q20 | iceblood | 1395 | 0 | 1395-1398 | 456 | 417-480 | 1421 | 316 | 546 | 0 | 0 | matches |
| Q20 | duckdb | 1837 | 431 | 1837-2044 | 1233 | 1127-1234 | 2515 | 397 | 547 | 15 | 0 | matches |
| Q20 | clickhouse | 4255 | 557 | 4255-4290 | 1030 | 988-1114 | 4919 | 189 | 709 | 5 | 0 | matches |
| Q21 | iceblood | 1795 | 0 | 1795-1841 | 1334 | 1263-1347 | 1817 | 296 | 361 | 6 | 0 | matches |
| Q21 | duckdb | 2932 | 348 | 2932-3044 | 2751 | 2423-2754 | 3535 | 385 | 363 | 14 | 0 | matches |
| Q21 | clickhouse | 5636 | 453 | 5636-5729 | 3157 | 2920-3224 | 6211 | 185 | 779 | 6 | 0 | matches |
| Q22 | iceblood | 611 | 0 | 611-612 | 319 | 315-344 | 621 | 46 | 70 | 3 | 0 | matches |
| Q22 | duckdb | 859 | 176 | 859-870 | 564 | 549-627 | 1276 | 63 | 69 | 7 | 0 | matches |
| Q22 | clickhouse | 1232 | 229 | 1232-1236 | 553 | 549-598 | 1557 | 40 | 107 | 3 | 0 | matches |
