---
{}
---

{{ cross_reference|safe }}
# iceblood Driver {{ version }}

{{ heading|safe }}

This driver provides access to [iceblood](https://github.com/nicosuave/iceblood), a SQL engine for Apache Iceberg tables. The driver contains the engine and runs it in the application's process. With a `uri`, it queries an iceblood server instead, or as well. The driver is developed in [iceblood's repository](https://github.com/nicosuave/iceblood/tree/main/pkg/adbc).

:::{note}
The tables below were tested with the engine in the application's process and over `uri`, where the server was started with `--allow-writes`. With the option `adbc.iceblood.process`, there is no bulk ingestion, and a query with parameters takes one row of them at a time.
:::

## Installation

The iceblood driver can be installed with [dbc](https://docs.columnar.tech/dbc):

```bash
dbc install iceblood
```

On Linux, the driver needs glibc 2.34 or newer, as in Ubuntu 22.04, Debian 12 and RHEL 9. On macOS, it needs macOS 15 or newer and Apple silicon.

## Connecting

To query a folder of Iceberg tables, name it in the option `adbc.iceblood.folder`:

```python
from adbc_driver_manager import dbapi

conn = dbapi.connect(
    driver="iceblood",
    db_kwargs={"adbc.iceblood.folder": "/path/to/warehouse"},
)
```

Without a folder, `~/.iceblood/init.sql` says which catalogs to attach. A connection can attach others with SQL:

```sql
ATTACH 'https://catalog.example.com' AS lake (TYPE iceberg, SECRET my_secret);
```

To connect to a server started with `iceblood serve`, give its address:

```python
conn = dbapi.connect(
    driver="iceblood",
    db_kwargs={"uri": "https://iceblood.example.com:8123", "adbc.iceblood.token": "..."},
)
```

Note: The examples above are for Python using the [adbc-driver-manager](https://pypi.org/project/adbc-driver-manager) package but the process will be similar for other driver managers.

The [driver's documentation](https://github.com/nicosuave/iceblood/blob/main/pkg/adbc/README.md) lists all options and limits.

## Feature & Type Support

{{ features|safe }}

Not supported: statistics (`GetStatistics`), partitioned results, binding parameters by name, and foreign keys in `GetObjects`, since iceblood's SQL has none. Of the XDBC fields, `GetObjects` fills in the type's name and whether a column takes nulls. Maps, durations, unions and 256-bit decimals can't be bound or ingested.

Result columns don't carry the SQL type's name in their metadata.

Of the types for times, only `TIMESTAMP` takes a precision: `TIME(3)` and `TIMESTAMP(3) WITH TIME ZONE` are refused. Literals of the form `TIMESTAMP '...'` keep microseconds and drop further digits. For nanoseconds, use `TIME_NS`, `TIMESTAMP_NS` and `TIMESTAMPTZ_NS`.

### Types

{{ types|safe }}

{{ footnotes|safe }}

## Compatibility

{{ compatibility_info|safe }}
