# Arrow Flight SQL

`iceblood serve --flight-listen ADDRESS` also answers [Arrow Flight](https://arrow.apache.org/docs/format/Flight.html) and [Flight SQL](https://arrow.apache.org/docs/format/FlightSql.html), gRPC over HTTP/2, for the ADBC, JDBC and ODBC drivers of Flight SQL and for `pyarrow.flight`.

```sh
ICEBLOOD_TOKEN=secret iceblood serve --flight-listen 127.0.0.1:8815
```

```python
import adbc_driver_flightsql.dbapi as flightsql

with flightsql.connect("grpc://127.0.0.1:8815", db_kwargs={"username": "me", "password": "secret"}) as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT id, total FROM shop.orders WHERE id > ?", (1,))
        print(cur.fetch_arrow_table())
```

```python
import pyarrow.flight as fl

client = fl.FlightClient("grpc://127.0.0.1:8815")
options = fl.FlightCallOptions(headers=[(b"authorization", b"Bearer secret")])
info = client.get_flight_info(fl.FlightDescriptor.for_command(b"SELECT count(*) FROM shop.orders"), options)
print(client.do_get(info.endpoints[0].ticket, options).read_all())
```

The port is closed by default. HTTP stays on `--listen`, with the same tables, limits and queue. Python programs don't need Flight: the [ADBC driver](server.md#adbc-driver) of iceblood reads results in parallel streams.

Tested with pyarrow and the ADBC driver for Flight SQL.

## Signing in

Every call carries `authorization`: `Bearer` with `ICEBLOOD_TOKEN`, an [API key](authentication.md#api-keys) or a token of an [identity provider](authentication.md#identity-providers), or `Basic` with a [user and password](authentication.md#users-and-passwords). With `Basic`, the password can also be `ICEBLOOD_TOKEN`, with any user name. [Scopes](authentication.md#scopes) are the same as over HTTP.

`Handshake` checks a user and password and returns a `Bearer` value for the calls after it (`authenticate_basic_token` in pyarrow). That value contains the password, so keep it as secret.

An address that other machines can reach requires a token or `--auth-config`. With `--cert` and `--key` the port speaks only TLS: connect to `grpc+tls://`.

## Calls

| Call | |
|---|---|
| `GetFlightInfo`, `GetSchema` | A Flight SQL command, SQL as the command's text, or a table as the path. Queries are planned here and run with `DoGet`. A statement that changes something runs in `GetFlightInfo`, once, and its ticket holds the answer, of 8 MiB at most |
| `DoGet` | The rows for a ticket, or for SQL as the ticket's text |
| `DoPut` | Updates, and parameters of prepared statements |
| `DoAction` | `CreatePreparedStatement`, `ClosePreparedStatement`, `BeginTransaction`, `EndTransaction`, `CancelFlightInfo`, `CancelQuery` |
| `ListFlights` | All tables, or those whose names contain the criteria |
| `DoExchange` | Not supported |

Of the metadata commands, `GetCatalogs`, `GetDbSchemas`, `GetTables`, `GetTableTypes` and `GetSqlInfo` have rows. Those for keys and XDBC types answer with none.

Transactions need `--allow-writes`, and `--transactions` and `--transaction-timeout` apply. The ADBC driver begins one unless `autocommit=True`, and binds each cursor to the transaction that was open when it was made.

Loading rows with `DoPut` (`adbc_ingest`) and several rows of parameters for one statement (`executemany`) don't work. Use `INSERT`, [`COPY`](sql.md), or `COPY FROM STDIN` over [PostgreSQL's protocol](postgresql.md#copy).

## Limits

- Calls on one connection start one after another, and their answers are sent side by side. Use one connection for each query that should run at the same time.
- The body of a call has 16 MiB at most, those of a connection 32 MiB together. A connection has 100 calls open at most.
- A client that reads nothing for 60 s loses its query.
- A caller keeps 1,024 prepared statements, and one that isn't used for an hour is closed.
- At most 128 connections sign in at once; others wait.
