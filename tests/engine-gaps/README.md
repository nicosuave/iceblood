# Shapes that other engines optimize

```sh
python tests/engine-gaps/gaps.py ./iceblood DIR [CASE...]
```

Times joins on ranges, `EXISTS` with an inequality, sorted input, wide footers and an unknown encoding against DuckDB on the same local
Parquet files, and compares the answers. Results and sources: [Velox, Photon and DataFusion](../../docs/research/velox-photon-datafusion.md).
About two minutes and 500 MB in DIR. A case that runs past 40 seconds is cut off and shown as `-`.

```sh
s3sim --port 9110 --latency-us 30000 ROOT &
python tests/engine-gaps/partitions.py ./iceblood 9110 BUCKET
```

Requests and bytes of a day filter on a day-partitioned Iceberg table with column bounds, with counts only and with neither. Needs `pyiceberg` and `s3fs`.
