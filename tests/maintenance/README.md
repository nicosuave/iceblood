# Checks of table maintenance

They change tables with iceblood and read them with other engines. Everything goes into a temporary directory.

```sh
pip install duckdb==2.0.1 duckdb-core-ext-iceberg duckdb-core-ext-avro "pyiceberg[pyarrow]" "moto[server]" boto3
blood build iceblood.main -o iceblood
python tests/maintenance/local.py iceblood
python tests/maintenance/rest.py iceblood tests/writes/rest_catalog.py
```

| Script | What it checks |
|---|---|
| `local.py` | Tags, branches, manifest rewriting, rollback, fast-forward, expiry and orphan files, on versions 2 and 3. PyIceberg reads the table after each step, and DuckDB at the end |
| `rest.py` | The same on simulated S3 (`moto`), behind a small REST catalog, [rest_catalog.py](../writes/rest_catalog.py), that has PyIceberg validate each commit |
