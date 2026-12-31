# Python

The `iceblood` package runs the engine from Python and returns results as Arrow, pandas, Polars, or tuples.

```python
import iceblood

iceblood.sql("SELECT * FROM 'orders.parquet' LIMIT 10")                      # prints the rows at a prompt
df = iceblood.sql("SELECT region, sum(total) AS total FROM shop.orders GROUP BY region").df()
```

## Installation

```sh
pip install iceblood
```

The package requires Python 3.10 or later and `pyarrow`. pandas and Polars are optional. The wheels contain the engine and also install the [`iceblood` command](cli.md).

| Platform | Requirements |
| --- | --- |
| Linux x86-64 | glibc 2.34 or later, a CPU with AVX2 |
| Linux ARM64 | glibc 2.34 or later |
| macOS | Apple Silicon, macOS 15 or later |
| Windows x86-64 | a CPU with AVX2 |

To install a [source build](getting-started.md#build-from-source) instead:

```sh
python/build.sh ./iceblood
pip install dist/iceblood-*.whl
```

The [dbt adapter](dbt.md) runs on this package.

To work on the package itself, run `pip install -e python` and set `ICEBLOOD_BINARY` to the engine.

## Connections

`iceblood.sql` uses a shared connection with the catalogs of `~/.iceblood/init.sql`. `iceblood.connect` opens another one:

```python
with iceblood.connect() as conn:                               # catalogs of ~/.iceblood/init.sql
    conn.sql("ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog', TOKEN getenv('TOKEN'))")
    conn.sql("USE prod.shop")
    table = conn.sql("SELECT * FROM orders WHERE id > ?", [100]).arrow()

conn = iceblood.connect("s3://bucket/warehouse", memory=8000)   # a folder of tables, without a catalog
```

| Option | Default | Description |
|---|---|---|
| `folder` | none | Directory or object-store URL of tables, as with [`--folder`](storage.md#table-name-resolution-and---folder-mode) |
| `init` | `~/.iceblood/init.sql` | Startup file, or `False` for none |
| `namespace` | from `USE` | Namespace of unqualified table names |
| `workers` | available cores | Worker threads |
| `memory`, `cache_memory` | 80% and 25% of RAM | [Memory limit](performance.md#memory) and data cache, in MB |
| `disk_cache`, `disk_cache_size` | off, `10000` | Directory and size in MB of the [disk cache](performance.md#local-disk-cache---disk-cache) |
| `temp` | system temp dir | Directory of spilled data |
| `env` | this process's | Environment variables of the engine, such as storage credentials |

- **Isolation**: Each connection is an engine process of its own, with its own session and cache. If a query crashes the engine, it raises `OperationalError`, the connection is closed, and the Python process is unaffected.
- **Concurrency**: A connection runs one statement at a time, and threads that share it take turns. For parallel queries open several connections, and divide `memory` and `workers` among them.
- **Fork**: A forked process can't use its parent's connections (`InterfaceError`). `iceblood.sql` opens a new one there.

## Results

`sql` (or `execute`, the same function) runs one or more statements and returns the result of the last one.

| Method | Returns |
|---|---|
| `arrow()` | `pyarrow.Table` |
| `df()` | `pandas.DataFrame`. `DECIMAL` and `HUGEINT` become `float64`, as in DuckDB; use `arrow()` or `pl()` for exact decimals |
| `pl()` | `polars.DataFrame` |
| `fetch_record_batch()` | `pyarrow.RecordBatchReader`, which streams a result larger than memory |
| `fetchone()`, `fetchmany(n)`, `fetchall()`, iteration | Tuples of Python values |
| `columns`, `types`, `schema`, `rowcount` | Column names, SQL types, Arrow schema, and number of rows |

Results also have an Arrow stream (`__arrow_c_stream__`), so Polars, DuckDB, and other Arrow libraries accept them directly.

Python has no dates outside the years 1 to 9999 and no time `24:00:00`. In tuples `infinity` and `-infinity` are the last and first value of `date` or `datetime`, and the others are text, as in DuckDB.

Rows are read once. If a statement runs before an earlier result is read to the end, the rest of that result is kept in Python's memory; results that are no longer referenced are cancelled.

## Parameters

`?` and `$1` take values from a list. They are sent as typed Arrow data, not inserted into the SQL. Numbers up to 38 digits, booleans, text, UUIDs, dates, timestamps, and `None` are supported.

```python
conn.sql("SELECT * FROM orders WHERE region = ? AND placed_at >= ?", ["eu", date(2026, 1, 1)])
```

## Python data as tables

`register` makes a DataFrame, an Arrow table or stream, or a dict of columns a temporary view:

```python
conn.register("updates", df)
conn.sql("MERGE INTO orders USING updates ON orders.id = updates.id WHEN MATCHED THEN UPDATE SET total = updates.total")
```

The data is copied into a temporary Parquet file. To load rows, register them and run `INSERT INTO ... SELECT`; `executemany` commits a snapshot for each row outside a transaction.

## Transactions

Statements commit by themselves unless a [transaction](tables.md#transactions) is open:

```python
with conn.transaction():         # commits at the end, rolls back after an exception
    conn.sql("DELETE FROM orders WHERE id = 1")
    conn.sql("INSERT INTO orders SELECT * FROM updates")
```

`conn.begin()`, `conn.commit()`, and `conn.rollback()` do the same step by step.

## Errors and cancellation

Errors are the classes of the DB-API (`iceblood.Error` and its subclasses), with `sqlstate`, `line`, and `column` attributes.

Ctrl-C cancels the running statement and raises `KeyboardInterrupt`; the connection stays usable. On Windows it takes effect when the statement ends. `conn.interrupt()` cancels from another thread, and the statement raises `iceblood.InterruptedError`.

## DB-API

The module implements [PEP 249](https://peps.python.org/pep-0249/) (`paramstyle` is `qmark`), so `pandas.read_sql(query, conn)` and `polars.read_database(query, conn.cursor())` work. Unlike the DB-API's default, connections autocommit.

To query a running [`iceblood serve`](server.md) from Python, either attach it in a session (`conn.sql("ATTACH 'https://host:8123' AS prod (TYPE iceblood, TOKEN getenv('TOKEN'))")`, see [Attached iceblood servers](storage.md#attached-iceblood-servers)) or use the [ADBC driver](server.md#adbc-driver).
