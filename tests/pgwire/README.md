# PostgreSQL wire protocol checks

End-to-end protocol contract suites, a differential PostgreSQL 16 oracle, and a 6-driver compatibility suite for `iceblood serve --pg-listen`.

```sh
python3 tests/pgwire/run.py ./iceblood
```

`run.py` runs the seven stdlib-only suites (also executed on every PR via `tests/quick.sh`):

| File | What it checks |
|---|---|
| `extended.py` | Extended Query (`Parse`/`Bind`/`Describe`/`Execute`/`Flush`/`Sync`/`Close`), `Describe('S')` vs `Describe('P')` format divergence, naming collisions (`42P05`/`42P03`), `POSTGRESQL_DEFAULT_NAME`, exact-boundary `PortalSuspended`, resume row counts, `Close('S')` preserving bound portals, `Sync`/`COMMIT` portal lifetime, deferred `22023`, `Flush` error-skip delivery, `DEALLOCATE` |
| `multistatement.py` | Startup `ParameterStatus`, empty/comment queries, lexer-aware multi-statement splitting, mid-batch error cutoff, nested `BEGIN` (`25001`), `25P02` aborted-tx gating (Simple & Extended), `COMMIT` in `'E'` returning `ROLLBACK`, `SET`/`SET LOCAL`/`RESET`/`DISCARD ALL` transactional GUC rollback, driver startup probes |
| `codecs.py` | Text & binary round-trips for `INT2/4/8` extremes, `FLOAT4/8` (`NaN`/`±Inf`), `DECIMAL(38,10)` extremes, `BOOL`/`DATE`/`TIME`/`TIMESTAMP`/`UUID`/`BYTEA`/`UTF-8`, mixed per-column formats, 1D/2D/empty/NULL arrays, 100k-row streaming `SELECT`, session format GUCs (`TimeZone` DST, `DateStyle`, `IntervalStyle`, `bytea_output`), malformed/truncated/overflow parameter errors |
| `copy.py` | Streaming `COPY TO STDOUT` (`TEXT`, `CSV`, `BINARY` `PGCOPY`), atomic multi-batch `COPY FROM STDIN` (`TEXT`/`CSV`/`BINARY` 13-type round-trip, mid-UTF-8 chunking, `HEADER`, column subset, `CopyFail`, disconnect & mid-tuple `22P04` rollback, `BEGIN`/`ROLLBACK`), Extended Query `COPY`, server-file/`PROGRAM` `42501` rejection |
| `faults.py` | CLI loopback/`mcp` guards, stalled TCP sockets, 1-byte TCP fragmentation, immediate EOF on `Terminate`, half-closed sockets mid-frame/COPY, oversized startup `FATAL 08P01`, CVE-2021-23222, PG 17 Direct TLS ALPN enforcement, SCRAM-SHA-256-PLUS channel binding, startup GUC allowlist, live in-flight v3.2 `CancelRequest` (`57014`), `statement_timeout` (`57014`), `idle_in_transaction_session_timeout` (`FATAL 25P03` + rollback), prepared statement count cap (`54000`) |
| `sessions.py` | Users of `--auth-config` and their scopes, slowed guessing, which settings are refused, a session's time zone in the engine, read-only transactions, `COPY` options and malformed rows, bounded portals, `statement_timeout`, clients that leave, don't read or never sign in |
| `outcomes.py` | Changes that are cancelled around their commit or lose their engine: 57014 without more only if nothing changed, and `08007` |

`tests/quick.sh` also runs the PostgreSQL 16 differential oracle and multi-driver integration suite in CI (`Compare with DuckDB`, using the drivers in `tests/requirements.txt`, plus `node-postgres` and `pgx/v5` when present locally or when `PGWIRE_REQUIRE_ALL_DRIVERS=1`):

```sh
python3 tests/pgwire/differential.py ./iceblood   # byte-for-byte wire parity against local PostgreSQL 16
python3 tests/pgwire/drivers.py ./iceblood        # psql (\copy + \l/\dn/\dt/\dv/\d), psycopg3 (binary COPY), asyncpg (1D/2D arrays), psycopg2+SQLAlchemy (inspect()), node-postgres, pgx/v5 (CopyFrom)
```
