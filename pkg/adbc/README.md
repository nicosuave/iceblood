# The ADBC driver

A shared library that any [ADBC](https://arrow.apache.org/adbc/) client can load to query an iceblood
server: Python's `adbc_driver_manager`, pandas, Polars, and the driver managers of C, C++, Go, Rust, R and
others. Results are Arrow data from the server's memory to the client's.

```sh
blood build pkg/adbc --emit cdylib -o libadbc_driver_iceblood.so
```

```python
import adbc_driver_manager.dbapi as adbc

with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so",
                  db_kwargs={"uri": "http://localhost:8123"}, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("select l_shipmode, count(*) from lineitem group by 1")
        print(cur.fetch_arrow_table())
```

## Options

| Option | Set on | Meaning |
|---|---|---|
| `uri` | database | The server's address: `http://host[:8123]` or `https://host[:port]`. Required |
| `adbc.iceblood.token` | database | The server's token |
| `adbc.iceblood.ca_file` | database | PEM certificates to trust instead of the system's |
| `adbc.iceblood.max_streams` | any | Connections that one result may be read from, 1 to 64. 8 by default |
| `adbc.iceblood.compression` | any | `none`, `lz4`, `zstd`, or `auto`: by the round-trip time, none on the same machine, LZ4 in the same network and Zstd farther away |
| `adbc.telemetry.trace_parent` | any | A W3C `traceparent`: the server's [traces](../../docs/tracing.md) of queries go under that span. Empty for none |

## What works

Queries, their schema without running them (`ExecuteSchema`), cancelling from another thread,
`GetInfo`, `GetObjects`, `GetTableSchema` and `GetTableTypes`, in ADBC 1.0 and 1.1. Statements of one
connection can run at the same time, from any threads, and results can be read in any order. Rows come in
the query's order.

There is one catalog, without a name. A nested namespace is a schema with dots in its name, and tables in no
namespace are in a schema without a name.

## Parameters

A query can have parameters, `?` or `$1`, `$2` and so on. Their values travel beside the SQL as typed Arrow
data and never become part of its text:

```python
cur.execute("select count(*) from lineitem where l_shipmode = ? and l_shipdate < ?", ["AIR", date(1995, 1, 1)])
```

A query runs with one row of values. They can be numbers, decimals of 128 bits, booleans, text, dates,
timestamps and nulls. Binding by name isn't supported.

## Limits

`INSERT`, `UPDATE`, `DELETE` and other statements that change tables work when the server runs with
`--allow-writes`, and answer with the number of rows. With autocommit off, statements run in a [transaction](../../docs/server.md#transactions).

Not there yet: partitioned results, statistics and bulk ingestion.

## Inside

`pkg/client` speaks [the protocol](../../docs/protocol.md) and knows nothing of C. This package decodes
Arrow's IPC messages into columns (`decode.blood`), copies them into memory that C frees
(`export.blood`), and answers ADBC's calls (`driver.blood`). Every length and offset from the network is
checked before a client gets a pointer.
