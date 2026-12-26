# dbt's test suite for adapters

Runs every test of `dbt-tests-adapter` that applies, and [test_iceblood.py](test_iceblood.py) for what only this adapter has.

```sh
python3 -m venv .venv
.venv/bin/pip install -e python -e dbt "dbt-tests-adapter==1.21.0" pytest-xdist "pyiceberg[sql-sqlite,pyarrow]==0.12.0" "moto[server]" boto3
.venv/bin/python -m pytest tests/dbt --engine ./iceblood --on catalog -n 4
```

`--on` says where the tables are: `catalog` (the default, [rest_catalog.py](../writes/rest_catalog.py)), `folder`, or `server` (`iceblood serve` in front of that catalog). `--target FILE` takes
that part of a profile from a YAML file instead, for a real catalog. Each run takes under a minute on 4 cores.

| Target | Passed | Skipped | Failed |
|---|---|---|---|
| REST catalog | 262 | 56 | 0 |
| Folder | 262 | 56 | 0 |
| Server | 260 | 58 | 0 |
| Apache Polaris 1.7.0, started by [up.sh](../polaris/README.md) | 262 | 56 | 0 |

With dbt-core 1.12.8 and dbt-tests-adapter 1.21.0; 22 of the passed tests are those of `test_iceblood.py`. dbt-core 1.11.17 fails four on options that it doesn't have yet, `dbt seed --empty` and `dbt run-operation --sql`. Skipped are:

| Tests | Reason |
|---|---|
| Grants, Python models, functions, materialized views, zero-copy clones | Not supported, see [current limitations](../../docs/dbt.md#current-limitations) |
| Rollback of a failed `run-operation` | Its statements commit one by one |
| `get_catalog_for_single_relation` | An optional method |
| Backslash escapes, and a `current_timestamp` without time zone | Alternatives to two tests that pass |
| `SET` in a `sql_header`, on a server | A server has no `SET` |

`test_adapter.py` collects the classes, so that tests of a newer version run without a change here, and lists what is skipped. [overrides.py](overrides.py) has the expectations that name Postgres types, messages or generated SQL, restated
for iceblood, and the fixtures with SQL that DuckDB's dialect lacks. For a folder it also takes the database out of the table names in the fixtures' SQL, as the adapter does.
