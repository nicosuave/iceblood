# Server and clients

`iceblood serve` answers SQL over HTTP with Apache Arrow streams, which any Arrow library reads:

```sh
iceblood serve
curl -s --data 'select count(*) from orders' http://127.0.0.1:8123/v1/query > result.arrows
```

A client can read a large result as several streams at once, compressed with LZ4 or Zstandard.
Values for `?` or `$1` in a query travel beside it as Arrow, never as part of its text.
[The HTTP protocol](protocol.md) describes it all. It only reads, unless it is started with
`--allow-writes`. To listen where other machines can connect, set
`ICEBLOOD_TOKEN`, which clients then send as a bearer token, and give `--cert` and `--key` for HTTPS.
It serves every catalog that [`~/.iceblood/init.sql`](storage.md#iceberg-rest-catalogs) attaches, or the file that `--init` names.
Queries can name only the tables in them. `--allow-paths` lets them name any path or URL that the
server itself can read, [Parquet files](parquet.md) included. `COPY .. TO` needs both options.
A result is held in memory until it is read.

Queries run in engine processes, which the server starts from its own program as it needs them, at most
two for each query that may run at once (`--queries`) and two more. A query that crashes takes its engine
with it, and the unread results of any others that shared it, but not the server, which starts a new one.

`--memory` and `--temp` work as for `iceblood`, for each query that runs, and the default is shared
by the queries that may run at once. Only the user who runs the server
can read the files. They go away with the query, and if an engine crashes or the server is killed, with
that.

On Linux the engines share what they read of tables: `--cache-memory` is one cache for all of them, in `/dev/shm`. It is
gone when the server ends, also when it is killed. Where `/dev/shm` holds less than a third of `--cache-memory`, as in
Docker without `--shm-size`, and on macOS and Windows, each engine keeps its own share of `--cache-memory` instead, and
engines then fetch the same data again.

## Reading results

Any Arrow library reads them. From Python with `pyarrow`:

```python
import urllib.request, pyarrow as pa

reply = urllib.request.urlopen("http://127.0.0.1:8123/v1/query", data=b"select count(*) from notes")
print(pa.ipc.open_stream(reply).read_all())
```

An error is JSON with a status of 400 or more:

```json
{"error":{"message":"there is no column nope","sqlstate":"42000","line":1,"column":8}}
```

## With a token and HTTPS

```sh
ICEBLOOD_TOKEN=secret ./iceblood serve --listen 0.0.0.0:8123 --cert cert.pem --key key.pem

curl --cacert cert.pem -H 'Authorization: Bearer secret' https://localhost:8123/v1/tables
```

The TLS is Blood's, which has not been audited. On a network you don't trust, put a proxy you do trust in front.

## ADBC

The [ADBC driver](../pkg/adbc/README.md) is a shared library that Python, Go, Rust, R and other ADBC clients load.

```sh
blood build pkg/adbc --emit cdylib -o libadbc_driver_iceblood.so   # .dylib on macOS, .dll on Windows
pip install adbc_driver_manager pyarrow
```

```python
import adbc_driver_manager.dbapi as adbc

options = {"uri": "https://localhost:8123", "adbc.iceblood.token": "secret", "adbc.iceblood.ca_file": "cert.pem"}
with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so", db_kwargs=options, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("select id, body from notes where id > ? order by id", [1])
        print(cur.fetch_arrow_table())
```
