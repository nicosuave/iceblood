# sqllogictest files

`run.py` runs files in the sqllogictest format, in DuckDB's dialect or SQLite's (`--dialect sqlite`), on iceblood and sorts every statement and query into a class. `suite.py`
runs DuckDB's own suite, `test/sql` of version 2.0.1. It fetches the sources once, checks their SHA-256 and keeps them in `$ICEBLOOD_LOGIC` or the temporary directory. No file of
DuckDB's is in this repository.

```sh
python3 tests/logic/suite.py ./iceblood                        # part of quick.sh: the files that have passed whole; an error if one doesn't
python3 tests/logic/suite.py ./iceblood test/sql/window --show 5
python3 tests/logic/suite.py ./iceblood all --out all.jsonl    # all 5,243 files, about 5 minutes on 4 cores
python3 tests/logic/selftest.py ./iceblood                      # part of quick.sh
FILES=40 tests/logic/sqlite.sh ./iceblood                       # 40 of SQLite's 622 files
```

| Class | |
|---|---|
| `passed` | The expected result, or an error where one is expected. The error's words aren't compared |
| `wrong` | Another result than expected |
| `crashed`, `hung` | The engine ended, or gave no answer within `--timeout` seconds |
| `accepted` | No error where one is expected |
| `error` | An error where a result is expected |
| `order` | The expected rows in another order, mostly for queries without `ORDER BY`. Also other rows for a `LIMIT` without `ORDER BY` after `SET preserve_insertion_order = false`, if they and the expected ones are all among the rows without the `LIMIT` |
| `blocked` | Failed, and uses something that an earlier failed statement should have made |
| `unsupported` | Refused for something iceblood doesn't have on purpose. `rules.py` has the reasons: DuckDB's plans, storage, options, indexes, extensions |
| `limitation` | The runner can't do it, or DuckDB fails it in this runner too (`--control`) |
| `skipped` | `require`, `skipif`, `mode skip` |

A `CREATE TABLE` with `FOREIGN KEY` or `REFERENCES` is `unsupported`, and the runner then makes the table without them (`loosened.py`), so that what follows is tested. An error that only a foreign key gives is `unsupported` too, and what depends on the rows it should have kept out is `blocked`.

Only `passed` counts as passed. An expected error that is refused for one of the reasons in `rules.py` counts as `unsupported`, since it says nothing about what the test is for.

- **Control**: `suite.py .. all` first runs the suite on the DuckDB from `requirements.txt` through the same runner, which passes 95.7% of the records that run. What fails there is
  `limitation`: files that need a debug build, an extension or DuckDB's own Arrow and Python paths.
- **Doubles**: equal to 12 digits. Where the file gives fewer, within 1% as in DuckDB's runner; the report counts those.
- **SQLite's dialect**: columns are compared as its runner prints them, `%d` for `I` and `%.3f` for `R`. `/` between integers becomes `//`; a wrong result of a query with `/` is asked again with
  `//` throughout. `CREATE INDEX` is `unsupported`, and keys are left out of `CREATE TABLE`.
- **Connections** of a test are processes of their own here, so `SET immediate_transaction_mode` and `SET default_null_order`, which count for the whole database in DuckDB, are repeated in each.
- **Databases**: DuckDB's first database is called `memory`. Files that name it, or attach `':memory:'`, run in a database in memory of that name, without a folder. The others run in `--folder`, with
  `main.` taken out of their names, and so do files that start again or use several connections.
- **Concurrent loops** run one round after the other.
- **`parquet_files.py`** reads the 500 Parquet files of DuckDB's test data with both engines and compares all values.
- **`parquet_values.py`** has PyArrow and DuckDB write times of day in every unit and decimals of 38 to 76 digits in every encoding, and compares queries on them between the engines.
- **`selftest.py`** gives the runner records with wrong values, rows, orders, hashes, labels and errors, and checks the class of each.
- **`passing.txt`** lists the files that passed whole, on DuckDB as well. The class `order` doesn't fail this run, as the order of a query without `ORDER BY` can
  change from one to the next. Add to it when more do; never take one out to make a change pass.
