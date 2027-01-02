# Checks of table maintenance

They change tables with iceblood and read them with other engines. Everything goes into a temporary directory.

```sh
pip install duckdb==2.0.1 duckdb-core-ext-iceberg duckdb-core-ext-avro "pyiceberg[pyarrow]" "moto[server]" boto3 datasketches mmh3
blood build iceblood.main -o iceblood
python tests/maintenance/local.py iceblood
python tests/maintenance/compact.py iceblood 1
python tests/maintenance/stats.py iceblood
python tests/maintenance/adopt.py iceblood
python tests/maintenance/relocate.py iceblood
python tests/maintenance/report.py iceblood
python tests/maintenance/rich.py iceblood
python tests/maintenance/rest.py iceblood tests/writes/rest_catalog.py
```

| Script | What it checks |
|---|---|
| `local.py` | Tags, branches, manifest rewriting, rollback, fast-forward, expiry and orphan files, on versions 2 and 3. PyIceberg reads the table after each step, and DuckDB at the end |
| `compact.py` | Random inserts, deletes, updates and compactions on tables of both versions and several partitionings, compared with DuckDB after each step, row ids included. Then compactions while two others write. Takes the seed as its second argument |
| `stats.py` | Distinct counts and partition statistics, on both versions. Each sketch's hashes are worked out again from PyIceberg's bytes, DataSketches reads it, and the partitions are compared with the manifests as PyIceberg reads them |
| `adopt.py` | Files of DuckDB and PyArrow added to tables, tables registered under another name, and manifests with wrong sizes and counts repaired |
| `relocate.py` | Tables moved to another path, whole and then version by version. The original is taken away, and PyIceberg reads every snapshot as before |
| `report.py` | `maintenance_report`: its calls are made one after the other until nothing is due, and the rows stay the same |
| `rich.py` | Variant and geometry columns keep their values through compaction |
| `rest.py` | The same on simulated S3 (`moto`), behind a small REST catalog, `tests/writes/rest_catalog.py`, that has PyIceberg validate each commit |
| `s3_killed.py` | An `expire_snapshots` on simulated S3 that is killed halfway: the next expiry and DROP still work, and DROP leaves nothing behind |
