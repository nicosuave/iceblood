# Checks behind the lakehouse engine research

What [docs/research/lakehouse-engines.md](../../docs/research/lakehouse-engines.md) measured on iceblood. Needs `pyiceberg`.

| Script | What it does |
|---|---|
| `measure.py ICEBLOOD [ROWS]` | Prints expected groups before and after an append, peak memory of whole and per-partition grouping and joins, and time to decode manifests by worker count. Fails when the answers of the parts don't add up to the whole |
| `java_bounds.py ICEBLOOD` | Rewrites a manifest with the bounds that Iceberg's Java `add_files` records for `TIMESTAMP_MILLIS`, then counts rows before and after `repair_table`. Fails unless the repair restores the answer |

Both keep their tables in a temporary directory and take under a minute.
