# TPC-DS at scale factor 10

Simulated S3 store over HTTPS on one small machine (4 cores, 16 GB), 2026-12-23. iceblood main at 2f7a2ad,
DuckDB 2.0.1, ClickHouse 26.12.4. Every engine ran the same SQL over the same Iceberg tables: plain layout,
scale factor 10.

- Engines are pinned to three cores; the store and its TLS server run on the fourth. iceblood has 3 threads,
  the others 12.
- The store takes 20 ms to the first byte and sends 100 MB/s per connection, 600 MB/s in all.
- iceblood and ClickHouse may each keep 4,000 MB of file contents. DuckDB can't limit that alone and kept its
  default memory limit, 80% of the machine's. No query reads as much as any of these.
- Two cold processes and two warm runs for each query. Times are medians; the median of two is the lower one.
- Cold leaves out the statements that name each table in DuckDB and ClickHouse (Opening), though they already
  fetch its metadata. That favours those two.

DuckDB is much closer when it is handed the Parquet files instead: [what the comparison depends on](conditions.md).
[apps/bench](../../apps/bench/README.md) says what the columns mean and what this setup can't show. Treat gaps under
10% as noise. How to run it again: [tests/benchmark](../../tests/benchmark/README.md).

| iceblood against | Cold | Warm |
|---|---|---|
| DuckDB (99 queries) | 2.1x faster, ahead on 99 | 2.8x faster, ahead on 99 |
| ClickHouse (94 queries) | 3.3x faster, ahead on 94 | 2.7x faster, ahead on 93 |

Speeds are geometric means.

- **Lost:** Q51 warm to ClickHouse (0.91). Closest over DuckDB: Q97 (1.01 cold, 1.05 warm), Q2 cold (1.07) and
  Q59 warm (1.08).
- **Read more than DuckDB:** Q25 (254 MB against 115), Q17 (179 against 122), Q2 (66 against 43) and Q29 (about 9%).
  The rest match.
- **Answers:** all of iceblood's match DuckDB's own tables. ClickHouse refuses Q47, Q49, Q57, Q66 and Q75. Its Q2,
  Q58, Q59 and Q78 differ, because its decimal division keeps fewer digits.
- Q33, Q56, Q60, Q66, Q71 and Q77 were run again two hours after the rest, for all three engines, once a ClickHouse
  setting that broke five of them was gone.

| Query | Engine | Cold ms | Opening ms | Cold range | Warm ms | Warm range | Process ms | Cold requests | Cold MB | Warm requests | Warm MB | Answer |
|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---:|---|
| Q1 | iceblood | 329 | 0 | 329-389 | 169 | 169-173 | 340 | 37 | 23 | 8 | 0 | matches |
| Q1 | duckdb | 755 | 353 | 755-782 | 440 | 440-458 | 1349 | 57 | 23 | 12 | 0 | matches |
| Q1 | clickhouse | 1162 | 452 | 1162-1168 | 535 | 535-568 | 1707 | 47 | 52 | 6 | 0 | matches |
| Q2 | iceblood | 627 | 0 | 627-655 | 360 | 360-395 | 637 | 95 | 66 | 0 | 0 | matches |
| Q2 | duckdb | 670 | 265 | 670-686 | 434 | 434-447 | 1189 | 78 | 43 | 11 | 0 | matches |
| Q2 | clickhouse | 800 | 344 | 800-810 | 473 | 473-556 | 1237 | 68 | 91 | 8 | 0 | row 1 column 6 is 3.37, not 3.38 |
| Q3 | iceblood | 511 | 0 | 511-547 | 209 | 209-251 | 525 | 127 | 158 | 3 | 0 | matches |
| Q3 | duckdb | 776 | 262 | 776-804 | 472 | 472-479 | 1294 | 184 | 159 | 9 | 0 | matches |
| Q3 | clickhouse | 1377 | 341 | 1377-1383 | 308 | 308-335 | 1823 | 93 | 242 | 3 | 0 | matches |
| Q4 | iceblood | 2177 | 0 | 2177-2208 | 1364 | 1364-1437 | 2203 | 279 | 491 | 37 | 0 | matches |
| Q4 | duckdb | 2816 | 433 | 2816-2854 | 2525 | 2525-2528 | 3531 | 385 | 492 | 19 | 0 | matches |
| Q4 | clickhouse | 7339 | 562 | 7339-7546 | 3527 | 3527-4586 | 8033 | 197 | 730 | 54 | 0 | matches |
| Q5 | iceblood | 1083 | 0 | 1083-1131 | 361 | 361-409 | 1105 | 352 | 327 | 2 | 0 | matches |
| Q5 | duckdb | 2006 | 864 | 2006-2044 | 1239 | 1239-1249 | 3119 | 415 | 329 | 33 | 0 | matches |
| Q5 | clickhouse | 1929 | 1114 | 1929-2036 | 945 | 945-948 | 3161 | 284 | 584 | 14 | 1 | matches |
| Q6 | iceblood | 481 | 0 | 481-491 | 172 | 172-181 | 493 | 102 | 95 | 13 | 0 | matches |
| Q6 | duckdb | 1165 | 436 | 1165-1200 | 702 | 702-704 | 1841 | 153 | 96 | 17 | 0 | matches |
| Q6 | clickhouse | 1406 | 561 | 1406-1411 | 456 | 456-458 | 2063 | 87 | 160 | 7 | 0 | matches |
| Q7 | iceblood | 768 | 0 | 768-815 | 290 | 290-339 | 784 | 280 | 294 | 18 | 0 | matches |
| Q7 | duckdb | 1268 | 437 | 1268-1294 | 700 | 700-805 | 1978 | 318 | 295 | 15 | 0 | matches |
| Q7 | clickhouse | 2506 | 565 | 2506-2766 | 787 | 787-872 | 3170 | 112 | 484 | 5 | 0 | matches |
| Q8 | iceblood | 469 | 0 | 469-581 | 215 | 215-223 | 479 | 142 | 99 | 6 | 0 | matches |
| Q8 | duckdb | 1104 | 435 | 1104-1131 | 587 | 587-671 | 1787 | 207 | 101 | 16 | 0 | matches |
| Q8 | clickhouse | 1488 | 562 | 1488-1613 | 372 | 372-399 | 2143 | 120 | 185 | 6 | 0 | matches |
| Q9 | iceblood | 1522 | 0 | 1522-1666 | 1179 | 1179-1215 | 1536 | 142 | 138 | 0 | 0 | matches |
| Q9 | duckdb | 2515 | 176 | 2515-2617 | 2224 | 2224-2251 | 2925 | 157 | 139 | 20 | 0 | matches |
| Q9 | clickhouse | 3764 | 232 | 3764-3969 | 2761 | 2761-2774 | 4086 | 126 | 237 | 16 | 0 | matches |
| Q10 | iceblood | 468 | 0 | 468-493 | 203 | 203-221 | 482 | 137 | 40 | 14 | 0 | matches |
| Q10 | duckdb | 1379 | 610 | 1379-1385 | 746 | 746-783 | 2225 | 169 | 41 | 23 | 0 | matches |
| Q10 | clickhouse | 2042 | 781 | 2042-2067 | 569 | 569-575 | 2929 | 126 | 230 | 9 | 0 | matches |
| Q11 | iceblood | 1149 | 0 | 1149-1269 | 864 | 864-880 | 1165 | 208 | 201 | 10 | 0 | matches |
| Q11 | duckdb | 1772 | 350 | 1772-1778 | 1485 | 1485-1832 | 2364 | 246 | 202 | 14 | 0 | matches |
| Q11 | clickhouse | 4112 | 455 | 4112-4278 | 2138 | 2138-2788 | 4667 | 176 | 451 | 24 | 0 | matches |
| Q12 | iceblood | 330 | 0 | 330-342 | 117 | 117-127 | 340 | 44 | 44 | 6 | 0 | matches |
| Q12 | duckdb | 583 | 267 | 583-604 | 298 | 298-301 | 1063 | 72 | 44 | 9 | 0 | matches |
| Q12 | clickhouse | 804 | 350 | 804-807 | 178 | 178-184 | 1241 | 46 | 81 | 3 | 0 | matches |
| Q13 | iceblood | 1164 | 0 | 1164-1225 | 497 | 497-590 | 1186 | 397 | 387 | 16 | 0 | matches |
| Q13 | duckdb | 1868 | 532 | 1868-1938 | 1214 | 1214-1252 | 2628 | 331 | 386 | 18 | 0 | matches |
| Q13 | clickhouse | 3503 | 691 | 3503-3646 | 1045 | 1045-1077 | 4316 | 134 | 707 | 6 | 0 | matches |
| Q14 | iceblood | 1872 | 0 | 1872-1932 | 1274 | 1274-1331 | 1893 | 309 | 255 | 13 | 0 | matches |
| Q14 | duckdb | 4492 | 537 | 4492-4756 | 3549 | 3549-3640 | 5312 | 334 | 259 | 35 | 0 | matches |
| Q14 | clickhouse | 32708 | 708 | 32708-32792 | 34087 | 34087-34088 | 33562 | 302 | 610 | 57 | 0 | matches |
| Q15 | iceblood | 319 | 0 | 319-324 | 125 | 125-129 | 328 | 43 | 18 | 9 | 0 | matches |
| Q15 | duckdb | 877 | 360 | 877-945 | 463 | 463-500 | 1512 | 61 | 18 | 12 | 0 | matches |
| Q15 | clickhouse | 921 | 471 | 921-961 | 370 | 370-411 | 1529 | 55 | 57 | 4 | 1 | matches |
| Q16 | iceblood | 308 | 0 | 308-327 | 94 | 94-94 | 316 | 59 | 31 | 9 | 0 | matches |
| Q16 | duckdb | 894 | 444 | 894-899 | 464 | 464-482 | 1578 | 92 | 30 | 16 | 0 | matches |
| Q16 | clickhouse | 1239 | 581 | 1239-1248 | 333 | 333-350 | 1925 | 69 | 98 | 6 | 0 | matches |
| Q17 | iceblood | 839 | 0 | 839-894 | 345 | 345-351 | 854 | 234 | 179 | 8 | 0 | matches |
| Q17 | duckdb | 1500 | 531 | 1500-1518 | 760 | 760-809 | 2281 | 276 | 122 | 20 | 0 | matches |
| Q17 | clickhouse | 2642 | 687 | 2642-2700 | 836 | 836-877 | 3434 | 118 | 368 | 8 | 0 | matches |
| Q18 | iceblood | 495 | 0 | 495-507 | 218 | 218-239 | 508 | 73 | 54 | 13 | 0 | matches |
| Q18 | duckdb | 1303 | 531 | 1303-1304 | 691 | 691-747 | 2088 | 106 | 54 | 19 | 0 | matches |
| Q18 | clickhouse | 2006 | 690 | 2006-2045 | 797 | 797-813 | 2798 | 112 | 325 | 7 | 0 | matches |
| Q19 | iceblood | 695 | 0 | 695-708 | 284 | 284-294 | 713 | 219 | 182 | 0 | 0 | matches |
| Q19 | duckdb | 1437 | 532 | 1437-1456 | 800 | 800-933 | 2230 | 249 | 183 | 18 | 0 | matches |
| Q19 | clickhouse | 2123 | 693 | 2123-2231 | 603 | 603-604 | 2939 | 122 | 310 | 6 | 0 | matches |
| Q20 | iceblood | 265 | 0 | 265-272 | 86 | 86-92 | 273 | 35 | 20 | 7 | 0 | matches |
| Q20 | duckdb | 545 | 266 | 545-559 | 271 | 271-284 | 1051 | 51 | 20 | 9 | 0 | matches |
| Q20 | clickhouse | 843 | 346 | 843-919 | 196 | 196-260 | 1288 | 63 | 85 | 10 | 22 | matches |
| Q21 | iceblood | 238 | 0 | 238-244 | 88 | 88-92 | 245 | 32 | 16 | 8 | 0 | matches |
| Q21 | duckdb | 641 | 358 | 641-669 | 357 | 357-367 | 1259 | 51 | 16 | 12 | 0 | matches |
| Q21 | clickhouse | 925 | 463 | 925-945 | 292 | 292-335 | 1491 | 39 | 26 | 4 | 0 | matches |
| Q22 | iceblood | 667 | 0 | 667-713 | 536 | 536-733 | 676 | 47 | 47 | 6 | 0 | matches |
| Q22 | duckdb | 2408 | 269 | 2408-2459 | 2255 | 2255-2409 | 2917 | 64 | 48 | 9 | 0 | matches |
| Q22 | clickhouse | 2770 | 343 | 2770-2904 | 1980 | 1980-2258 | 3226 | 35 | 58 | 3 | 0 | matches |
| Q23 | iceblood | 3216 | 0 | 3216-3354 | 2439 | 2439-2501 | 3259 | 281 | 240 | 12 | 1 | matches |
| Q23 | duckdb | 6374 | 533 | 6374-7372 | 5946 | 5946-6666 | 7190 | 316 | 245 | 26 | 0 | matches |
| Q23 | clickhouse | 10377 | 687 | 10377-10907 | 5654 | 5654-6318 | 11197 | 189 | 754 | 18 | 0 | matches |
| Q24 | iceblood | 719 | 0 | 719-760 | 311 | 311-327 | 734 | 228 | 195 | 10 | 0 | matches |
| Q24 | duckdb | 1665 | 532 | 1665-1686 | 1008 | 1008-1131 | 2451 | 259 | 196 | 18 | 0 | matches |
| Q24 | clickhouse | 2930 | 688 | 2930-2961 | 1113 | 1113-1121 | 3728 | 136 | 363 | 12 | 0 | matches |
| Q25 | iceblood | 959 | 0 | 959-994 | 423 | 423-426 | 982 | 264 | 254 | 23 | 0 | matches |
| Q25 | duckdb | 1424 | 532 | 1424-1450 | 771 | 771-784 | 2221 | 236 | 115 | 20 | 0 | matches |
| Q25 | clickhouse | 2949 | 693 | 2949-3001 | 811 | 811-828 | 3791 | 130 | 454 | 8 | 0 | matches |
| Q26 | iceblood | 397 | 0 | 397-416 | 148 | 148-157 | 407 | 89 | 80 | 8 | 0 | matches |
| Q26 | duckdb | 914 | 445 | 914-939 | 497 | 497-516 | 1625 | 116 | 81 | 15 | 0 | matches |
| Q26 | clickhouse | 1655 | 576 | 1655-1904 | 560 | 560-639 | 2359 | 95 | 262 | 5 | 0 | matches |
| Q27 | iceblood | 783 | 0 | 783-817 | 367 | 367-378 | 804 | 323 | 265 | 13 | 0 | matches |
| Q27 | duckdb | 1373 | 447 | 1373-1373 | 838 | 838-853 | 2090 | 347 | 267 | 15 | 0 | matches |
| Q27 | clickhouse | 3614 | 579 | 3614-3660 | 2583 | 2583-2961 | 4324 | 141 | 669 | 15 | 1 | matches |
| Q28 | iceblood | 1200 | 0 | 1200-1389 | 971 | 971-1007 | 1215 | 173 | 162 | 0 | 0 | matches |
| Q28 | duckdb | 2168 | 92 | 2168-2355 | 2013 | 2013-2223 | 2537 | 137 | 163 | 8 | 0 | matches |
| Q28 | clickhouse | 3520 | 123 | 3520-3656 | 2515 | 2515-2591 | 3777 | 79 | 236 | 6 | 0 | matches |
| Q29 | iceblood | 979 | 0 | 979-994 | 371 | 371-413 | 993 | 283 | 203 | 14 | 0 | matches |
| Q29 | duckdb | 1715 | 534 | 1715-1764 | 956 | 956-975 | 2507 | 345 | 187 | 23 | 0 | matches |
| Q29 | clickhouse | 2753 | 691 | 2753-2758 | 918 | 918-923 | 3577 | 134 | 433 | 8 | 0 | matches |
| Q30 | iceblood | 411 | 0 | 411-450 | 178 | 178-195 | 421 | 30 | 22 | 8 | 0 | matches |
| Q30 | duckdb | 847 | 354 | 847-852 | 483 | 483-526 | 1425 | 57 | 22 | 13 | 0 | matches |
| Q30 | clickhouse | 1218 | 461 | 1218-1236 | 544 | 544-547 | 1782 | 45 | 35 | 8 | 1 | matches |
| Q31 | iceblood | 589 | 0 | 589-608 | 271 | 271-329 | 601 | 176 | 132 | 5 | 0 | matches |
| Q31 | duckdb | 1296 | 357 | 1296-1303 | 878 | 878-894 | 1901 | 199 | 133 | 14 | 0 | matches |
| Q31 | clickhouse | 3137 | 466 | 3137-3192 | 1544 | 1544-1641 | 3733 | 140 | 361 | 18 | 0 | matches |
| Q32 | iceblood | 215 | 0 | 215-215 | 59 | 59-62 | 221 | 33 | 20 | 6 | 0 | matches |
| Q32 | duckdb | 570 | 271 | 570-594 | 315 | 315-319 | 1074 | 57 | 21 | 11 | 0 | matches |
| Q32 | clickhouse | 927 | 355 | 927-951 | 262 | 262-283 | 1390 | 66 | 102 | 5 | 0 | matches |
| Q33 | iceblood | 802 | 0 | 802-837 | 271 | 271-283 | 817 | 237 | 238 | 8 | 0 | matches |
| Q33 | duckdb | 1510 | 526 | 1510-1518 | 993 | 993-1014 | 2292 | 320 | 238 | 27 | 0 | matches |
| Q33 | clickhouse | 2290 | 683 | 2290-2342 | 1032 | 1032-1108 | 3077 | 181 | 523 | 18 | 11 | matches |
| Q34 | iceblood | 450 | 0 | 450-485 | 245 | 245-252 | 463 | 180 | 49 | 9 | 0 | matches |
| Q34 | duckdb | 1122 | 448 | 1122-1186 | 686 | 686-709 | 1827 | 233 | 51 | 15 | 0 | matches |
| Q34 | clickhouse | 1494 | 576 | 1494-1521 | 460 | 460-469 | 2198 | 83 | 237 | 5 | 0 | matches |
| Q35 | iceblood | 693 | 0 | 693-701 | 334 | 334-359 | 705 | 139 | 40 | 14 | 0 | matches |
| Q35 | duckdb | 1548 | 623 | 1548-1581 | 981 | 981-995 | 2420 | 171 | 41 | 23 | 0 | matches |
| Q35 | clickhouse | 2251 | 812 | 2251-2336 | 835 | 835-839 | 3176 | 126 | 230 | 9 | 0 | matches |
| Q36 | iceblood | 720 | 0 | 720-733 | 320 | 320-330 | 737 | 272 | 246 | 0 | 0 | matches |
| Q36 | duckdb | 1234 | 357 | 1234-1333 | 809 | 809-896 | 1861 | 310 | 248 | 12 | 0 | matches |
| Q36 | clickhouse | 2755 | 464 | 2755-2822 | 2129 | 2129-2161 | 3335 | 151 | 590 | 10 | 0 | matches |
| Q37 | iceblood | 312 | 0 | 312-323 | 93 | 93-96 | 321 | 54 | 40 | 6 | 0 | matches |
| Q37 | duckdb | 748 | 355 | 748-775 | 349 | 349-387 | 1352 | 83 | 41 | 12 | 0 | matches |
| Q37 | clickhouse | 1049 | 464 | 1049-1078 | 300 | 300-313 | 1601 | 57 | 71 | 4 | 0 | matches |
| Q38 | iceblood | 924 | 0 | 924-958 | 753 | 753-798 | 936 | 130 | 39 | 10 | 0 | matches |
| Q38 | duckdb | 1620 | 445 | 1620-1647 | 1181 | 1181-1249 | 2297 | 157 | 41 | 19 | 0 | matches |
| Q38 | clickhouse | 2236 | 580 | 2236-2320 | 1304 | 1304-1350 | 2929 | 112 | 242 | 9 | 0 | matches |
| Q39 | iceblood | 563 | 0 | 563-568 | 357 | 357-363 | 593 | 29 | 12 | 8 | 0 | matches |
| Q39 | duckdb | 1091 | 358 | 1091-1152 | 815 | 815-959 | 1724 | 48 | 12 | 12 | 0 | matches |
| Q39 | clickhouse | 1276 | 464 | 1276-1290 | 714 | 714-812 | 1862 | 43 | 17 | 8 | 0 | matches |
| Q40 | iceblood | 297 | 0 | 297-316 | 80 | 80-93 | 305 | 54 | 26 | 10 | 0 | matches |
| Q40 | duckdb | 818 | 447 | 818-859 | 431 | 431-438 | 1569 | 81 | 26 | 15 | 0 | matches |
| Q40 | clickhouse | 1274 | 585 | 1274-1313 | 420 | 420-496 | 1973 | 75 | 74 | 10 | 23 | matches |
| Q41 | iceblood | 186 | 0 | 186-189 | 74 | 74-75 | 191 | 10 | 0 | 2 | 0 | matches |
| Q41 | duckdb | 255 | 93 | 255-264 | 128 | 128-134 | 619 | 16 | 0 | 4 | 0 | matches |
| Q41 | clickhouse | 220 | 124 | 220-228 | 99 | 99-102 | 429 | 11 | 2 | 2 | 0 | matches |
| Q42 | iceblood | 495 | 0 | 495-510 | 223 | 223-238 | 509 | 119 | 158 | 11 | 0 | matches |
| Q42 | duckdb | 830 | 269 | 830-845 | 469 | 469-471 | 1362 | 184 | 159 | 9 | 0 | matches |
| Q42 | clickhouse | 1550 | 353 | 1550-1615 | 475 | 475-509 | 2038 | 93 | 242 | 3 | 0 | matches |
| Q43 | iceblood | 449 | 0 | 449-457 | 214 | 214-219 | 460 | 125 | 67 | 11 | 0 | matches |
| Q43 | duckdb | 854 | 270 | 854-872 | 520 | 520-546 | 1420 | 153 | 69 | 9 | 0 | matches |
| Q43 | clickhouse | 1287 | 354 | 1287-1297 | 422 | 422-439 | 1748 | 120 | 170 | 3 | 0 | matches |
| Q44 | iceblood | 1052 | 0 | 1052-1055 | 820 | 820-949 | 1075 | 124 | 172 | 22 | 0 | matches |
| Q44 | duckdb | 1645 | 181 | 1645-1679 | 1221 | 1221-1302 | 2090 | 206 | 174 | 10 | 0 | matches |
| Q44 | clickhouse | 2028 | 239 | 2028-2071 | 1128 | 1128-1164 | 2390 | 117 | 302 | 6 | 0 | matches |
| Q45 | iceblood | 396 | 0 | 396-423 | 147 | 147-165 | 405 | 57 | 40 | 10 | 0 | matches |
| Q45 | duckdb | 1043 | 446 | 1043-1096 | 622 | 622-671 | 1752 | 89 | 40 | 16 | 0 | matches |
| Q45 | clickhouse | 1087 | 583 | 1087-1091 | 299 | 299-307 | 1776 | 67 | 79 | 6 | 0 | matches |
| Q46 | iceblood | 860 | 0 | 860-959 | 504 | 504-527 | 879 | 239 | 181 | 4 | 0 | matches |
| Q46 | duckdb | 1827 | 536 | 1827-1844 | 1131 | 1131-1203 | 2671 | 305 | 183 | 19 | 0 | matches |
| Q46 | clickhouse | 2386 | 691 | 2386-2550 | 792 | 792-813 | 3214 | 130 | 397 | 7 | 0 | matches |
| Q47 | iceblood | 922 | 0 | 922-950 | 608 | 608-632 | 949 | 146 | 136 | 12 | 0 | matches |
| Q47 | duckdb | 2084 | 359 | 2084-2096 | 1575 | 1575-1582 | 2727 | 194 | 137 | 12 | 0 | matches |
| Q47 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 47. DB::Exception: Unknown expression or function identifier `d_year`. In scope WITH v1 AS (SELECT i_category, i_brand, s_store_name, s_company_name, d_year, d_moy, sum(ss_sales_price) AS sum_sales, avg(sum(ss_sales_price)) OVER (PARTITION BY i_category, i_brand, s_store_name, s_company_name, d_year) AS avg_monthly_sales, rank() OVER (PARTITION BY i_category, i_brand, s_store_name, s_company_name ORDER BY d_year ASC, d_moy ASC) AS rn FROM item, store_sales, date_dim, store WHERE (ss_item_sk = i_item_sk) AND (ss_sold_date_sk = d_date_sk) AND (ss_store_sk = s_store_sk) AND ((d_year = 1999) OR ((d_year = (1999 - 1)) AND (d_moy = 12)) OR ((d_year = (1999 + 1)) AND (d_moy = 1))) GROUP BY i_category, i_brand, s_store_name, s_company_name, d_year, d_moy), v2 AS (SELECT v1.i_category, v1.i_brand, v1.s_store_name, v1.s_company_name, v1.d_year, v1.d_moy, v1.avg_monthly_sales, v1.sum_sales, v1_lag.sum_sales AS psum, v1_lead.sum_sales AS nsum FROM v1, v1 AS v1_lag, v1 AS v1_lead WHERE (v1.i_category = v1_lag.i_category) AND (v1.i_category = v1_lead.i_category) AND (v1.i_brand = v1_lag.i_brand) AND (v1.i_brand = v1_lead.i_brand) AND (v1.s_store_name = v1_lag.s_store_name) AND (v1.s_store_name = v1_lead.s_store_name) AND (v1.s_company_name = v1_lag.s_company_name) AND (v1.s_company_name = v1_lead.s_company_name) AND (v1.rn = (v1_lag.rn + 1)) AND (v1.rn = (v1_lead.rn - 1))) SELECT * FROM v2 WHERE (d_year = 1999) AND (avg_monthly_sales > 0) AND (multiIf(avg_monthly_sales > 0, abs(sum_sales - avg_monthly_sales) / avg_monthly_sales, NULL) > 0.1) ORDER BY sum_sales - avg_monthly_sales ASC, 1 ASC, 2 ASC, 3 ASC, 4 ASC, 5 ASC, 6 ASC, 7 ASC, 8 ASC, 9 ASC, 10 ASC LIMIT 100. (UNKNOWN_IDENTIFIER) |
| Q48 | iceblood | 881 | 0 | 881-1059 | 377 | 377-392 | 898 | 234 | 212 | 0 | 0 | matches |
| Q48 | duckdb | 1477 | 447 | 1477-1504 | 1080 | 1080-1123 | 2220 | 263 | 213 | 15 | 0 | matches |
| Q48 | clickhouse | 3036 | 578 | 3036-3699 | 1084 | 1084-1092 | 3756 | 97 | 517 | 5 | 0 | matches |
| Q49 | iceblood | 1259 | 0 | 1259-1365 | 493 | 493-534 | 1285 | 303 | 412 | 32 | 0 | matches |
| Q49 | duckdb | 1805 | 798 | 1805-1816 | 1155 | 1155-1245 | 2866 | 430 | 417 | 23 | 0 | matches |
| Q49 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 47. DB::Exception: Unknown expression identifier `catalog.item`. Maybe you meant: ['CATALOG.item']. In scope SELECT 'catalog' AS channel, catalog.item, catalog.return_ratio, catalog.return_rank, catalog.currency_rank FROM (SELECT item, return_ratio, currency_ratio, rank() OVER (ORDER BY return_ratio ASC) AS return_rank, rank() OVER (ORDER BY currency_ratio ASC) AS currency_rank FROM (SELECT cs.cs_item_sk AS item, (CAST(sum(coalesce(cr.cr_return_quantity, 0)), 'decimal(15, 4)') / CAST(sum(coalesce(cs.cs_quantity, 0)), 'decimal(15, 4)')) AS return_ratio, (CAST(sum(coalesce(cr.cr_return_amount, 0)), 'decimal(15, 4)') / CAST(sum(coalesce(cs.cs_net_paid, 0)), 'decimal(15, 4)')) AS currency_ratio FROM catalog_sales AS cs LEFT JOIN catalog_returns AS cr ON ((cs.cs_order_number = cr.cr_order_number) AND (cs.cs_item_sk = cr.cr_item_sk)), date_dim WHERE (cr.cr_return_amount > 10000) AND (cs.cs_net_profit > 1) AND (cs.cs_net_paid > 0) AND (cs.cs_quantity > 0) AND (cs_sold_date_sk = d_date_sk) AND (d_year = 2001) AND (d_moy = 12) GROUP BY cs.cs_item_sk) AS in_cat) AS CATALOG WHERE ((catalog.return_rank <= 10) OR (catalog.currency_rank <= 10)). (UNKNOWN_IDENTIFIER) |
| Q50 | iceblood | 700 | 0 | 700-732 | 338 | 338-367 | 714 | 202 | 128 | 0 | 0 | matches |
| Q50 | duckdb | 1368 | 357 | 1368-1427 | 913 | 913-1015 | 2012 | 209 | 129 | 13 | 0 | matches |
| Q50 | clickhouse | 1639 | 463 | 1639-1704 | 508 | 508-545 | 2221 | 81 | 270 | 5 | 0 | matches |
| Q51 | iceblood | 2368 | 0 | 2368-2483 | 2241 | 2241-2278 | 2400 | 135 | 164 | 6 | 0 | matches |
| Q51 | duckdb | 3199 | 356 | 3199-3535 | 3400 | 3400-3445 | 3842 | 189 | 165 | 10 | 0 | matches |
| Q51 | clickhouse | 3635 | 464 | 3635-3780 | 2039 | 2039-2551 | 4240 | 116 | 281 | 4 | 0 | matches |
| Q52 | iceblood | 471 | 0 | 471-521 | 214 | 214-221 | 484 | 139 | 158 | 7 | 0 | matches |
| Q52 | duckdb | 805 | 267 | 805-815 | 435 | 435-440 | 1306 | 184 | 159 | 9 | 0 | matches |
| Q52 | clickhouse | 1560 | 349 | 1560-1666 | 409 | 409-447 | 2021 | 93 | 242 | 3 | 0 | matches |
| Q53 | iceblood | 446 | 0 | 446-557 | 206 | 206-217 | 458 | 161 | 136 | 12 | 0 | matches |
| Q53 | duckdb | 954 | 357 | 954-955 | 538 | 538-576 | 1572 | 195 | 137 | 12 | 0 | matches |
| Q53 | clickhouse | 1701 | 465 | 1701-1942 | 487 | 487-499 | 2275 | 102 | 278 | 4 | 0 | matches |
| Q54 | iceblood | 563 | 0 | 563-590 | 192 | 192-192 | 574 | 160 | 98 | 16 | 0 | matches |
| Q54 | duckdb | 1496 | 712 | 1496-1530 | 877 | 877-899 | 2471 | 250 | 140 | 27 | 0 | matches |
| Q54 | clickhouse | 2698 | 920 | 2698-2743 | 748 | 748-821 | 3740 | 182 | 403 | 13 | 5 | matches |
| Q55 | iceblood | 488 | 0 | 488-492 | 228 | 228-239 | 502 | 145 | 158 | 0 | 0 | matches |
| Q55 | duckdb | 784 | 269 | 784-825 | 443 | 443-481 | 1349 | 184 | 159 | 9 | 0 | matches |
| Q55 | clickhouse | 1454 | 352 | 1454-1487 | 404 | 404-475 | 1925 | 93 | 242 | 3 | 0 | matches |
| Q56 | iceblood | 792 | 0 | 792-825 | 283 | 283-298 | 811 | 226 | 241 | 9 | 0 | matches |
| Q56 | duckdb | 1497 | 529 | 1497-1515 | 1014 | 1014-1018 | 2298 | 324 | 241 | 27 | 0 | matches |
| Q56 | clickhouse | 2272 | 678 | 2272-2463 | 885 | 885-1040 | 3047 | 172 | 476 | 16 | 3 | matches |
| Q57 | iceblood | 379 | 0 | 379-503 | 191 | 191-223 | 388 | 59 | 29 | 8 | 0 | matches |
| Q57 | duckdb | 1086 | 353 | 1086-1098 | 838 | 838-958 | 1683 | 79 | 29 | 12 | 0 | matches |
| Q57 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 47. DB::Exception: Unknown expression or function identifier `d_year`. In scope WITH v1 AS (SELECT i_category, i_brand, cc_name, d_year, d_moy, sum(cs_sales_price) AS sum_sales, avg(sum(cs_sales_price)) OVER (PARTITION BY i_category, i_brand, cc_name, d_year) AS avg_monthly_sales, rank() OVER (PARTITION BY i_category, i_brand, cc_name ORDER BY d_year ASC, d_moy ASC) AS rn FROM item, catalog_sales, date_dim, call_center WHERE (cs_item_sk = i_item_sk) AND (cs_sold_date_sk = d_date_sk) AND (cc_call_center_sk = cs_call_center_sk) AND ((d_year = 1999) OR ((d_year = (1999 - 1)) AND (d_moy = 12)) OR ((d_year = (1999 + 1)) AND (d_moy = 1))) GROUP BY i_category, i_brand, cc_name, d_year, d_moy), v2 AS (SELECT v1.i_category, v1.i_brand, v1.cc_name, v1.d_year, v1.d_moy, v1.avg_monthly_sales, v1.sum_sales, v1_lag.sum_sales AS psum, v1_lead.sum_sales AS nsum FROM v1, v1 AS v1_lag, v1 AS v1_lead WHERE (v1.i_category = v1_lag.i_category) AND (v1.i_category = v1_lead.i_category) AND (v1.i_brand = v1_lag.i_brand) AND (v1.i_brand = v1_lead.i_brand) AND (v1.cc_name = v1_lag.cc_name) AND (v1.cc_name = v1_lead.cc_name) AND (v1.rn = (v1_lag.rn + 1)) AND (v1.rn = (v1_lead.rn - 1))) SELECT * FROM v2 WHERE (d_year = 1999) AND (avg_monthly_sales > 0) AND (multiIf(avg_monthly_sales > 0, abs(sum_sales - avg_monthly_sales) / avg_monthly_sales, NULL) > 0.1) ORDER BY sum_sales - avg_monthly_sales ASC NULLS FIRST, 1 ASC, 2 ASC, 3 ASC, 4 ASC, 5 ASC, 6 ASC, 7 ASC, 8 ASC, 9 ASC LIMIT 100. (UNKNOWN_IDENTIFIER) |
| Q58 | iceblood | 719 | 0 | 719-730 | 284 | 284-292 | 733 | 171 | 218 | 38 | 0 | matches |
| Q58 | duckdb | 1566 | 443 | 1566-1572 | 913 | 913-951 | 2260 | 269 | 219 | 25 | 0 | matches |
| Q58 | clickhouse | 2408 | 579 | 2408-2467 | 897 | 897-983 | 3099 | 160 | 357 | 22 | 22 | row 1 column 3 is 105, not 105.74994999121058 |
| Q59 | iceblood | 798 | 0 | 798-983 | 674 | 674-751 | 811 | 109 | 67 | 14 | 0 | matches |
| Q59 | duckdb | 1049 | 268 | 1049-1080 | 727 | 727-771 | 1562 | 127 | 69 | 12 | 0 | matches |
| Q59 | clickhouse | 2043 | 351 | 2043-2097 | 1099 | 1099-1117 | 2502 | 125 | 170 | 8 | 0 | row 1 column 4 is 0.82, not 0.8297201463409137 |
| Q60 | iceblood | 846 | 0 | 846-858 | 363 | 363-364 | 867 | 237 | 238 | 6 | 0 | matches |
| Q60 | duckdb | 1558 | 532 | 1558-1589 | 1019 | 1019-1123 | 2381 | 321 | 238 | 27 | 0 | matches |
| Q60 | clickhouse | 2489 | 686 | 2489-2546 | 1160 | 1160-1204 | 3298 | 188 | 550 | 17 | 6 | matches |
| Q61 | iceblood | 887 | 0 | 887-946 | 481 | 481-525 | 901 | 192 | 213 | 13 | 0 | matches |
| Q61 | duckdb | 2023 | 621 | 2023-2059 | 1406 | 1406-1448 | 2932 | 321 | 215 | 27 | 0 | matches |
| Q61 | clickhouse | 3167 | 804 | 3167-3171 | 1442 | 1442-1539 | 4090 | 166 | 340 | 13 | 0 | matches |
| Q62 | iceblood | 249 | 0 | 249-257 | 103 | 103-124 | 256 | 51 | 25 | 10 | 0 | matches |
| Q62 | duckdb | 786 | 442 | 786-798 | 488 | 488-511 | 1449 | 76 | 25 | 15 | 0 | matches |
| Q62 | clickhouse | 834 | 572 | 834-840 | 313 | 313-318 | 1493 | 62 | 48 | 5 | 0 | matches |
| Q63 | iceblood | 529 | 0 | 529-531 | 181 | 181-193 | 544 | 155 | 136 | 8 | 0 | matches |
| Q63 | duckdb | 959 | 356 | 959-975 | 544 | 544-549 | 1554 | 196 | 137 | 12 | 0 | matches |
| Q63 | clickhouse | 1654 | 460 | 1654-1687 | 480 | 480-488 | 2224 | 102 | 278 | 4 | 0 | matches |
| Q64 | iceblood | 1335 | 0 | 1335-1341 | 525 | 525-560 | 1354 | 334 | 425 | 20 | 0 | matches |
| Q64 | duckdb | 3240 | 1149 | 3240-3383 | 2274 | 2274-2292 | 4637 | 445 | 427 | 45 | 0 | matches |
| Q64 | clickhouse | 6645 | 1477 | 6645-6767 | 2803 | 2803-2898 | 8267 | 259 | 620 | 38 | 0 | matches |
| Q65 | iceblood | 1307 | 0 | 1307-1386 | 943 | 943-1038 | 1335 | 166 | 139 | 24 | 0 | matches |
| Q65 | duckdb | 1878 | 357 | 1878-2032 | 1565 | 1565-1641 | 2493 | 197 | 140 | 14 | 0 | matches |
| Q65 | clickhouse | 2589 | 470 | 2589-2674 | 1467 | 1467-1529 | 3168 | 104 | 278 | 6 | 0 | matches |
| Q66 | iceblood | 449 | 0 | 449-465 | 179 | 179-199 | 460 | 110 | 102 | 16 | 0 | matches |
| Q66 | duckdb | 1175 | 529 | 1175-1233 | 767 | 767-773 | 1947 | 169 | 102 | 22 | 0 | matches |
| Q66 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 184. DB::Exception: Aggregate function sum(jan_sales) AS jan_sales is found inside another aggregate function in query. (ILLEGAL_AGGREGATION) |
| Q67 | iceblood | 3106 | 0 | 3106-4012 | 2638 | 2638-2965 | 3163 | 197 | 162 | 2 | 0 | matches |
| Q67 | duckdb | 6538 | 356 | 6538-6924 | 6375 | 6375-6641 | 7217 | 225 | 163 | 12 | 0 | matches |
| Q67 | clickhouse | 14498 | 467 | 14498-14500 | 12889 | 12889-12972 | 15154 | 73 | 426 | 4 | 0 | matches |
| Q68 | iceblood | 952 | 0 | 952-990 | 479 | 479-519 | 970 | 382 | 290 | 3 | 1 | matches |
| Q68 | duckdb | 1600 | 523 | 1600-1690 | 992 | 992-1131 | 2387 | 362 | 292 | 19 | 0 | matches |
| Q68 | clickhouse | 2792 | 673 | 2792-2805 | 739 | 739-770 | 3588 | 122 | 585 | 7 | 0 | matches |
| Q69 | iceblood | 496 | 0 | 496-499 | 190 | 190-215 | 507 | 139 | 41 | 14 | 0 | matches |
| Q69 | duckdb | 1458 | 614 | 1458-1460 | 842 | 842-843 | 2311 | 172 | 42 | 23 | 0 | matches |
| Q69 | clickhouse | 2134 | 793 | 2134-2344 | 694 | 694-735 | 3025 | 130 | 235 | 9 | 0 | matches |
| Q70 | iceblood | 649 | 0 | 649-732 | 436 | 436-487 | 659 | 141 | 97 | 10 | 0 | matches |
| Q70 | duckdb | 1046 | 265 | 1046-1168 | 811 | 811-836 | 1544 | 156 | 98 | 12 | 0 | matches |
| Q70 | clickhouse | 1738 | 343 | 1738-1857 | 819 | 819-912 | 2183 | 102 | 176 | 6 | 0 | matches |
| Q71 | iceblood | 647 | 0 | 647-711 | 248 | 248-273 | 671 | 195 | 235 | 8 | 0 | matches |
| Q71 | duckdb | 1481 | 531 | 1481-1536 | 878 | 878-944 | 2296 | 245 | 235 | 20 | 0 | matches |
| Q71 | clickhouse | 1759 | 687 | 1759-1921 | 617 | 617-662 | 2562 | 175 | 416 | 7 | 0 | matches |
| Q72 | iceblood | 785 | 0 | 785-801 | 511 | 511-514 | 797 | 131 | 111 | 17 | 0 | matches |
| Q72 | duckdb | 2281 | 794 | 2281-2376 | 1763 | 1763-1769 | 3344 | 216 | 154 | 29 | 0 | matches |
| Q72 | clickhouse | 33017 | 1009 | 33017-33225 | 48116 | 48116-53422 | 34167 | 127 | 222 | 11 | 0 | matches |
| Q73 | iceblood | 468 | 0 | 468-475 | 208 | 208-211 | 481 | 179 | 49 | 10 | 0 | matches |
| Q73 | duckdb | 1164 | 449 | 1164-1169 | 661 | 661-710 | 1893 | 233 | 51 | 15 | 0 | matches |
| Q73 | clickhouse | 1508 | 589 | 1508-1560 | 470 | 470-498 | 2227 | 83 | 237 | 5 | 0 | matches |
| Q74 | iceblood | 1082 | 0 | 1082-1136 | 700 | 700-742 | 1102 | 184 | 134 | 0 | 0 | matches |
| Q74 | duckdb | 2123 | 364 | 2123-2144 | 1644 | 1644-1785 | 2808 | 199 | 135 | 14 | 0 | matches |
| Q74 | clickhouse | 3747 | 470 | 3747-4001 | 1999 | 1999-2294 | 4353 | 141 | 335 | 24 | 0 | matches |
| Q75 | iceblood | 1776 | 0 | 1776-1779 | 997 | 997-1039 | 1813 | 287 | 313 | 15 | 0 | matches |
| Q75 | duckdb | 2901 | 709 | 2901-3074 | 1884 | 1884-1889 | 3888 | 374 | 315 | 28 | 0 | matches |
| Q75 | clickhouse |  |  |  |  |  |  | 0 | 0 | 0 | 0 | failed: Code: 43. DB::Exception: Illegal type Variant(Decimal(9, 2), Float64) of argument for aggregate function SUM: the alternatives of the Variant don't have a common supertype that can be inside Nullable. If it is the inferred common type of if/multiIf/coalesce/ifNull/array/map over numeric arguments, enable setting 'allow_lossy_numeric_supertype' to use a numeric supertype instead. (ILLEGAL_TYPE_OF_ARGUMENT) |
| Q76 | iceblood | 938 | 0 | 938-1007 | 480 | 480-525 | 961 | 281 | 281 | 13 | 0 | matches |
| Q76 | duckdb | 1579 | 534 | 1579-1620 | 1008 | 1008-1046 | 2383 | 369 | 284 | 19 | 0 | matches |
| Q76 | clickhouse | 2046 | 690 | 2046-2098 | 781 | 781-825 | 2873 | 186 | 564 | 9 | 0 | matches |
| Q77 | iceblood | 967 | 0 | 967-1045 | 341 | 341-349 | 983 | 294 | 308 | 52 | 0 | matches |
| Q77 | duckdb | 2109 | 787 | 2109-2158 | 1248 | 1248-1308 | 3171 | 392 | 308 | 34 | 0 | matches |
| Q77 | clickhouse | 2760 | 1022 | 2760-2924 | 879 | 879-919 | 3881 | 266 | 533 | 19 | 8 | matches |
| Q78 | iceblood | 3117 | 0 | 3117-3247 | 2185 | 2185-2243 | 3158 | 283 | 370 | 5 | 0 | matches |
| Q78 | duckdb | 3607 | 622 | 3607-3704 | 2744 | 2744-2914 | 4545 | 369 | 372 | 23 | 0 | matches |
| Q78 | clickhouse | 6363 | 811 | 6363-6421 | 3152 | 3152-3622 | 7392 | 157 | 724 | 9 | 0 | row 14 column 4 is 2.12, not 2.13 |
| Q79 | iceblood | 823 | 0 | 823-885 | 422 | 422-457 | 842 | 299 | 179 | 2 | 0 | matches |
| Q79 | duckdb | 1498 | 445 | 1498-1721 | 1030 | 1030-1144 | 2216 | 262 | 180 | 15 | 0 | matches |
| Q79 | clickhouse | 2133 | 580 | 2133-2187 | 636 | 636-705 | 2864 | 120 | 388 | 5 | 0 | matches |
| Q80 | iceblood | 1383 | 0 | 1383-1460 | 511 | 511-519 | 1409 | 414 | 466 | 16 | 0 | matches |
| Q80 | duckdb | 2694 | 1068 | 2694-2710 | 1607 | 1607-1653 | 4045 | 516 | 475 | 42 | 0 | matches |
| Q80 | clickhouse | 3349 | 1389 | 3349-3459 | 1318 | 1318-1386 | 4882 | 265 | 793 | 20 | 8 | matches |
| Q81 | iceblood | 369 | 0 | 369-386 | 162 | 162-162 | 378 | 33 | 22 | 8 | 0 | matches |
| Q81 | duckdb | 861 | 355 | 861-862 | 486 | 486-491 | 1455 | 58 | 22 | 13 | 0 | matches |
| Q81 | clickhouse | 1330 | 461 | 1330-1338 | 549 | 549-579 | 1884 | 49 | 38 | 8 | 0 | matches |
| Q82 | iceblood | 401 | 0 | 401-405 | 142 | 142-145 | 412 | 73 | 89 | 14 | 0 | matches |
| Q82 | duckdb | 837 | 358 | 837-868 | 388 | 388-392 | 1414 | 127 | 91 | 12 | 0 | matches |
| Q82 | clickhouse | 1385 | 466 | 1385-1431 | 386 | 386-405 | 1950 | 75 | 135 | 4 | 0 | matches |
| Q83 | iceblood | 349 | 0 | 349-352 | 111 | 111-123 | 356 | 47 | 25 | 10 | 0 | matches |
| Q83 | duckdb | 1030 | 445 | 1030-1078 | 655 | 655-655 | 1729 | 90 | 25 | 25 | 0 | matches |
| Q83 | clickhouse | 1389 | 579 | 1389-1397 | 512 | 512-557 | 2059 | 70 | 53 | 15 | 0 | matches |
| Q84 | iceblood | 334 | 0 | 334-379 | 120 | 120-121 | 341 | 41 | 18 | 11 | 0 | matches |
| Q84 | duckdb | 1035 | 531 | 1035-1037 | 539 | 539-540 | 1800 | 74 | 18 | 18 | 0 | matches |
| Q84 | clickhouse | 1157 | 693 | 1157-1166 | 292 | 292-296 | 1950 | 62 | 29 | 6 | 0 | matches |
| Q85 | iceblood | 717 | 0 | 717-738 | 464 | 464-481 | 732 | 112 | 86 | 10 | 0 | matches |
| Q85 | duckdb | 1345 | 622 | 1345-1383 | 794 | 794-846 | 2245 | 146 | 87 | 22 | 0 | matches |
| Q85 | clickhouse | 2489 | 806 | 2489-2512 | 692 | 692-718 | 3414 | 91 | 205 | 8 | 0 | matches |
| Q86 | iceblood | 299 | 0 | 299-299 | 110 | 110-114 | 307 | 43 | 40 | 6 | 0 | matches |
| Q86 | duckdb | 614 | 269 | 614-639 | 372 | 372-380 | 1117 | 71 | 41 | 9 | 0 | matches |
| Q86 | clickhouse | 806 | 349 | 806-833 | 234 | 234-307 | 1273 | 46 | 79 | 3 | 0 | matches |
| Q87 | iceblood | 1120 | 0 | 1120-1162 | 759 | 759-788 | 1141 | 130 | 39 | 10 | 0 | matches |
| Q87 | duckdb | 1778 | 446 | 1778-1849 | 1273 | 1273-1308 | 2499 | 157 | 41 | 19 | 0 | matches |
| Q87 | clickhouse | 2361 | 580 | 2361-2415 | 1253 | 1253-1285 | 3072 | 112 | 242 | 9 | 0 | matches |
| Q88 | iceblood | 806 | 0 | 806-860 | 759 | 759-778 | 815 | 114 | 24 | 8 | 0 | matches |
| Q88 | duckdb | 2600 | 357 | 2600-2624 | 2373 | 2373-2456 | 3222 | 191 | 25 | 40 | 0 | matches |
| Q88 | clickhouse | 3143 | 465 | 3143-3183 | 2421 | 2421-2459 | 3719 | 100 | 180 | 32 | 0 | matches |
| Q89 | iceblood | 541 | 0 | 541-575 | 180 | 180-191 | 553 | 184 | 136 | 0 | 0 | matches |
| Q89 | duckdb | 988 | 357 | 988-995 | 583 | 583-604 | 1592 | 195 | 137 | 12 | 0 | matches |
| Q89 | clickhouse | 1741 | 465 | 1741-1777 | 516 | 516-546 | 2335 | 102 | 278 | 4 | 0 | matches |
| Q90 | iceblood | 219 | 0 | 219-225 | 93 | 93-104 | 226 | 46 | 11 | 8 | 0 | matches |
| Q90 | duckdb | 763 | 356 | 763-763 | 453 | 453-527 | 1343 | 78 | 12 | 16 | 0 | matches |
| Q90 | clickhouse | 790 | 460 | 790-841 | 343 | 343-349 | 1340 | 57 | 39 | 8 | 0 | matches |
| Q91 | iceblood | 351 | 0 | 351-355 | 90 | 90-95 | 357 | 50 | 16 | 14 | 0 | matches |
| Q91 | duckdb | 1081 | 620 | 1081-1101 | 558 | 558-565 | 1944 | 84 | 16 | 21 | 0 | matches |
| Q91 | clickhouse | 1148 | 806 | 1148-1187 | 323 | 323-331 | 2047 | 72 | 32 | 7 | 0 | matches |
| Q92 | iceblood | 256 | 0 | 256-274 | 88 | 88-91 | 263 | 44 | 41 | 5 | 0 | matches |
| Q92 | duckdb | 692 | 266 | 692-703 | 385 | 385-391 | 1192 | 82 | 46 | 11 | 0 | matches |
| Q92 | clickhouse | 876 | 348 | 876-878 | 300 | 300-316 | 1306 | 48 | 79 | 5 | 0 | matches |
| Q93 | iceblood | 608 | 0 | 608-622 | 296 | 296-306 | 625 | 158 | 189 | 6 | 0 | matches |
| Q93 | duckdb | 1094 | 268 | 1094-1119 | 747 | 747-759 | 1616 | 165 | 190 | 9 | 0 | matches |
| Q93 | clickhouse | 1953 | 350 | 1953-1971 | 506 | 506-555 | 2403 | 71 | 424 | 3 | 0 | matches |
| Q94 | iceblood | 369 | 0 | 369-377 | 136 | 136-158 | 378 | 86 | 68 | 12 | 0 | matches |
| Q94 | duckdb | 962 | 444 | 962-968 | 506 | 506-541 | 1634 | 132 | 68 | 16 | 0 | matches |
| Q94 | clickhouse | 1251 | 578 | 1251-1284 | 338 | 338-395 | 1933 | 76 | 136 | 6 | 0 | matches |
| Q95 | iceblood | 459 | 0 | 459-486 | 193 | 193-193 | 467 | 86 | 68 | 10 | 0 | matches |
| Q95 | duckdb | 1917 | 445 | 1917-1987 | 1563 | 1563-1602 | 2635 | 133 | 68 | 17 | 0 | matches |
| Q95 | clickhouse | 3783 | 577 | 3783-3834 | 2273 | 2273-2299 | 4475 | 86 | 133 | 9 | 0 | matches |
| Q96 | iceblood | 241 | 0 | 241-295 | 122 | 122-136 | 247 | 114 | 24 | 8 | 0 | matches |
| Q96 | duckdb | 771 | 353 | 771-776 | 420 | 420-432 | 1353 | 163 | 25 | 12 | 0 | matches |
| Q96 | clickhouse | 1074 | 462 | 1074-1121 | 265 | 265-287 | 1626 | 72 | 180 | 4 | 0 | matches |
| Q97 | iceblood | 1198 | 0 | 1198-1230 | 909 | 909-920 | 1222 | 113 | 114 | 10 | 0 | matches |
| Q97 | duckdb | 1204 | 267 | 1204-1287 | 957 | 957-1037 | 1745 | 156 | 115 | 10 | 0 | matches |
| Q97 | clickhouse | 1987 | 350 | 1987-2164 | 1099 | 1099-1228 | 2439 | 89 | 224 | 4 | 0 | matches |
| Q98 | iceblood | 551 | 0 | 551-579 | 258 | 258-264 | 603 | 144 | 161 | 0 | 0 | matches |
| Q98 | duckdb | 914 | 266 | 914-937 | 524 | 524-545 | 1453 | 185 | 162 | 9 | 0 | matches |
| Q98 | clickhouse | 1426 | 349 | 1426-1609 | 332 | 332-363 | 1883 | 93 | 242 | 3 | 0 | matches |
| Q99 | iceblood | 290 | 0 | 290-302 | 138 | 138-162 | 301 | 61 | 18 | 10 | 0 | matches |
| Q99 | duckdb | 794 | 445 | 794-859 | 471 | 471-497 | 1459 | 84 | 18 | 15 | 0 | matches |
| Q99 | clickhouse | 940 | 575 | 940-990 | 379 | 379-412 | 1611 | 68 | 72 | 6 | 3 | matches |
