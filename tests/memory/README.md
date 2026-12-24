# Memory limit

```sh
python tests/memory/peak.py ./iceblood [--memory 700] [--slack 150] [--only 'wide join']
```

`peak.py` runs scans, aggregations, `count(DISTINCT)`, a window, and joins over synthetic Parquet files served by HTTP, once without
a limit and once with `--memory`. It samples `RssAnon` from `/proc` every 2 ms and fails if the peak is over the limit plus the
slack, if the answers differ, or if a query that can't spill (`list()` over 16M strings) isn't refused with an out-of-memory
error. Linux only. About a minute and a half, and 2 GB of memory.
