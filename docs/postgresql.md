# PostgreSQL clients

`iceblood serve --pg-listen ADDRESS` also answers in PostgreSQL's wire protocol (3.0 and 3.2), so that `psql`, drivers and tools for PostgreSQL can query Iceberg tables. The SQL stays iceblood's.

```sh
ICEBLOOD_TOKEN=secret iceblood serve --allow-writes --pg-listen 127.0.0.1:5432
export PGPASSWORD=secret
psql -h 127.0.0.1 -U me iceblood -c "SELECT count(*) FROM shop.orders"
psql -h 127.0.0.1 -U me iceblood -c "\copy shop.orders FROM 'orders.csv' WITH (FORMAT csv, HEADER)"
```

The port is closed by default. HTTP stays on `--listen`, with the same tables, limits and queue.

```python
import psycopg

with psycopg.connect("postgresql://me:secret@127.0.0.1:5432/iceblood", autocommit=True) as conn:
    print(conn.execute("SELECT id, total FROM shop.orders WHERE id > %s", (1,)).fetchall())
```

Tested with psql, psycopg 2 and 3, asyncpg, and SQLAlchemy (`postgresql+psycopg2://`, `postgresql+psycopg://`, `postgresql+asyncpg://`). Supports `to_regtype`, `to_regclass`, and `::regtype`/`::regclass` casts (stored and returned as numeric OIDs in Arrow IPC, Parquet, and Iceberg tables; shown as names in text outputs).

## Signing in

Passwords go through SCRAM-SHA-256. The password is `ICEBLOOD_TOKEN` with any user name, or that of a [user](authentication.md#users-and-passwords) in `--auth-config`, who then has the same [scopes](authentication.md#scopes) as over HTTP and the same [rights on tables](authentication.md#table-access). [Temporary passwords](authentication.md#temporary-passwords) work too; API keys and tokens of an identity provider don't. The database name is ignored.

An address that other machines can reach requires a token or `--auth-config`. With `--cert` and `--key`, connections may use TLS (`sslmode=require` or stricter, direct TLS included) and channel binding. Clients that don't ask for TLS are let in without it, as PostgreSQL does, so set `sslmode=verify-full` on theirs.

## COPY

| Statement | |
|---|---|
| `COPY table [(columns)] FROM STDIN` | All rows or none. The fastest way to load over this protocol |
| `COPY table [(columns)] TO STDOUT`, `COPY (query) TO STDOUT` | |

Both take the formats `text`, `csv` and `binary`, and the options `DELIMITER`, `NULL`, `HEADER`, `QUOTE` and `ESCAPE`. Server files and programs are refused with `42501`. Everything else is iceblood's own [`COPY`](sql.md).

## Transactions

`BEGIN` holds one of the server's [transactions](protocol.md#transactions) until the block ends, also with `READ ONLY`, so `--transactions` and `--transaction-timeout` apply. Without `--allow-writes`, all blocks are read-only. All isolation levels up to `REPEATABLE READ` read one snapshot; `SERIALIZABLE` is refused. `READ ONLY` is enforced, also for `nextval` and `setval` on stored sequences, and as in PostgreSQL a block can become `READ WRITE` only before its first query. Savepoints fail with `0A000`.

## Settings

`TimeZone`, `DateStyle`, `IntervalStyle`, `bytea_output`, `application_name`, `statement_timeout`, `idle_in_transaction_session_timeout` and the read-only settings of transactions work as in PostgreSQL. Settings that only tune PostgreSQL's planner, memory or logs are accepted without effect. Those that would change results but aren't supported fail, such as a `search_path` other than `main`, `public` and `pg_catalog`, or a `client_encoding` other than UTF-8.

## Differences from PostgreSQL

- `LISTEN`, `NOTIFY`, `PREPARE TRANSACTION`, replication, and `SCROLL`/`WITH HOLD` cursors don't exist. Forward-only `DECLARE`/`FETCH`/`CLOSE` cursors inside a transaction and portals with a row limit (`fetch_size`) do.
- Outside `BEGIN`, the statements of one simple query, or of one pipeline up to its `Sync`, commit one by one, so those before one that fails stay. PostgreSQL undoes them all.
- [`DO` blocks](sql.md#do-blocks) return command tag `DO`, emit `RAISE NOTICE`/`INFO`/`WARNING`/`DEBUG`/`LOG` as `NoticeResponse` and `RAISE EXCEPTION` as `P0001`, and commit each statement individually outside an explicit transaction.
- Rows of portals and cursors that are fetched in parts wait in the server: 64 MiB for all that a client has open, 256 MiB together. Beyond that the statement fails with `53200`.
- A message has 16 MiB at most, a row in `COPY` 48 MiB, and a connection keeps 4,096 prepared statements.
- Lists are arrays; structs, maps and `TIME_NS` are text. `TIMESTAMP_NS` loses what is below microseconds.
- At most 128 clients sign in at once; others wait.
