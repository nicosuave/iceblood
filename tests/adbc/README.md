# Checks of the ADBC driver

They use the driver the way its users do, from Python through `adbc_driver_manager`, and pyarrow checks every buffer that comes back.
Python is for these tests only.

```sh
blood build iceblood.main -o iceblood
packaging/driver.sh libadbc_driver_iceblood.so
pip install -r tests/adbc/requirements.txt
python tests/adbc/run.py
```

`run.py` starts the servers, runs every script below and stops the servers. It takes about 90 seconds, needs `openssl`, and exits with 1 if a check fails.
`--driver` and `--iceblood` name builds in other places, and `--damaged SECONDS` runs the damaged results for longer than 20 seconds.
`check_leaks.py` reads `/proc`, so it needs Linux.

CI also runs `python tests/adbc/smoke.py DRIVER ICEBLOOD` on the shared library and executable it just built.
It compiles `check_abi.c` with Clang against the pinned Apache ADBC header and calls the 1.0 and 1.1 driver
tables directly. Pass `--header PATH/TO/adbc.h` to use a local copy instead of downloading it. Linux CI adds
`--manager` to bind parameters, read an Arrow result after closing the connection and check option inheritance
through the Python driver manager. It runs `check_cancel.py`, `check_inside.py` and `check_ingest.py` too.

Against `standin.py`, a small server that follows `docs/protocol.md`, answers with DuckDB and misbehaves on request:

| Script | What it checks |
| --- | --- |
| `check_cancel.py` | Statement and connection cancellation during BEGIN and before the server knows the query id. Starts its own server |
| `check_driver.py` | Every Arrow type, compression, 1 to 8 streams, errors, broken results, metadata, options, cancelling, threads, lifetimes |
| `check_binding.py` | Parameters of every type and shape as the driver sends them, and those that it refuses |
| `check_leaks.py` | Memory and descriptors stay level |
| `check_damaged.py` | Results with random bytes changed don't crash the process |
| `check_hostile.py` | Rejection of dictionary keys out of range, text that isn't UTF-8, and buffers that claim too many bytes. Starts its own server |
| `check_lost_responses.py` | Lost responses: `08007` for a commit without a recorded outcome, no resend of statements that may write. Starts its own server |
| `check_old_server.py` | A server without parameters gets a clear error |
| `check_tls.py` | TLS, untrusted certificates, tokens |

Against `iceblood serve` over the tables that `make_tables.py` writes with PyIceberg:

| Script | What it checks |
| --- | --- |
| `check_results.py` | Decimal precision across batches, empty results, schema changes, missing rows and interruption after the first batch. Without a URL, runs only its own HTTP fixtures |
| `check_server.py` | Every value of a table of 2 million rows, metadata, cancelling, threads, 1,500 queries in a row, Polars, pandas, DuckDB |
| `check_parameters.py` | Parameters of every type there and back, in filters, limits and lists, and wrong ones |
| `check_transactions.py` | Autocommit off: commit, rollback, conflicts, metadata inside a transaction, close, threads. Server with `--allow-writes` |
| `check_attached.py` | The session beside a server: joins, settings, transactions that go on in it, read-only, places of errors, catalogs, cancelling on both sides, threads, forks. The same server |
| `check_ingest.py` | Bulk ingestion: nested columns, failures, transactions, temporary tables, more rows than fit into memory, cancelling. Several rows of parameters, prepared statements, current catalog and schema. The same server |
| `check_tls.py` | The same as above, against the real server |
| `check_inside.py` | The engine in the client's process: sessions, catalogs, values, transactions, threads, cancelling, the memory limit, forks, small stacks, traps, and what it leaves alone |
| `check_local.py` | The engine in a process of its own: options, folder, paths, `init.sql`, parameters, transactions, cancel, `GetObjects`, `read_only`, cleanup, fork, engine death, descriptors |

To run one script alone, start its server and give its address. `ICEBLOOD_ADBC` names the driver's library:

```sh
python tests/adbc/standin.py 8123 &
ICEBLOOD_ADBC=libadbc_driver_iceblood.so python tests/adbc/check_driver.py http://127.0.0.1:8123
```

## The Driver Foundry's validation suite

`validation/` runs the [suite](https://github.com/adbc-drivers/validation) that drivers on adbc-drivers.org have to pass, with the engine in the client's process and then over `uri` against a server that takes writes. It needs
Python 3.13, and takes a few seconds:

```sh
pip install -r tests/adbc/validation/requirements.txt
python tests/adbc/validation/run.py --driver libadbc_driver_iceblood.so --iceblood ./iceblood --pages .
```

With `--pages`, it writes `iceblood.md`, the driver's page for that site, whose tables of features and types come from the results.

- `suite/iceblood.py` says what the driver can do. A feature stays off if it isn't there, and the page then shows it as unsupported.
- `queries/` replaces parts of the suite's cases where iceblood has other types, such as microseconds where a case expects milliseconds.
  Each file says why, and most add a footnote to the page. [What differs from the suite](validation/README.md) lists them all, with the result without them.
