# Security regression tests

Regression tests for path confinement, delete safety and decoding of malformed files. Each script starts its own servers
and stub catalogs on loopback.

```sh
pip install -r tests/requirements.txt
blood build iceblood.main --release -o iceblood
python3 tests/security/places.py ./iceblood
python3 tests/security/lockdown.py ./iceblood
python3 tests/security/files.py ./iceblood            # or: files.py ./iceblood dv variant
```

| Script | Coverage |
|---|---|
| `places.py` | Out-of-root reads, writes and deletes through a server without `--allow-paths`, table locations supplied by a REST catalog, `COPY TO`, `register_table`, snapshot expiry and orphan removal against a `READ_ONLY` catalog, expression and CTE nesting limits |
| `lockdown.py` | Sessions with `enable_external_access` off: file functions, globs, links, tables whose metadata names other places, table properties and procedures, `COPY`, `EXPORT`/`IMPORT DATABASE`, `ATTACH`, secrets, settings, the shell's file commands, `iceblood serve` and `iceblood mcp` |
| `files.py` | Malformed Parquet, ORC, Avro, Puffin and manifest files, checked for error text, runtime and peak RSS, plus unusual but valid files that must still be read |

Related: `tests/cloud-stores/hostile.py` (credential scoping, endpoint validation), `tests/adbc/check_hostile.py` (malformed
Arrow IPC), and `hostile_tests.blood` in `pkg/iceberg`, `pkg/avro`, `pkg/orc`, `pkg/parquet` and `pkg/fts`.
