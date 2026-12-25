# WebAssembly

`apps/web` compiles the engine to a WebAssembly module that queries Iceberg tables and Parquet, CSV, and JSON files from a browser, without a server. It is the same parser, planner, scanner, and execution engine as the native binary. JavaScript supplies only HTTP (`fetch`), a clock, and random bytes.

In Node.js, use the [`iceblood` package](node.md), which runs the native engine.

## Installation

There is no release on npm yet. Pack the `iceblood-wasm` package from a [build of the module](#build-from-source):

```sh
node wasm/build.mjs                       # writes dist/iceblood-wasm-0.1.1.tgz
npm install dist/iceblood-wasm-*.tgz
```

The package has the module (22 MB, 8 MB with gzip), its worker, and TypeScript types. It depends on [`apache-arrow`](https://www.npmjs.com/package/apache-arrow).

| Setup | Configuration |
|---|---|
| Vite | `optimizeDeps: { exclude: ['iceblood-wasm'] }`. The dev server otherwise pre-bundles the package without its worker and module |
| webpack 5 | None |
| No bundler | An import map with `iceblood-wasm` (`src/index.js` of the package) and a single-file build of `apache-arrow`. Both can be on another server, such as a CDN |
| Server-side rendering | The package can be imported in Node.js; `connect` needs a page |

Serve `iceblood.wasm` as `application/wasm`, which lets the browser compile it while it downloads, and compressed. A content security policy has to allow `'wasm-unsafe-eval'` in `script-src`, and `blob:` in `worker-src` if the package is on another server.

## Usage

The API is that of the [Node.js package](node.md): the same [results](node.md#results), [types](node.md#types), and [parameters](node.md#parameters).

```js
import { connect } from 'iceblood-wasm'

const conn = await connect()   // starts a worker and loads the module
await conn.query(`ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog', TOKEN '${token}')`)
await conn.query('USE prod.shop')

const orders = await conn.query('SELECT status, count(*) AS n FROM orders WHERE id > ? GROUP BY status', [100])
await orders.rows()    // [{ status: 'open', n: 12n }, ...]; or arrow(), batches(), values(), first(), for await

const url = await conn.addFile('events.parquet', file)   // a File, Blob, ArrayBuffer, or typed array
await conn.query(`SELECT count(*) FROM '${url}'`)

await conn.register('updates', [{ id: 1, total: 9.5 }])  // an array of objects as a temporary view
await conn.close()
```

| Function | Description |
|---|---|
| `connect(options)` | Opens a connection: a worker with a session and cache of its own |
| `query(sql, parameters)` | Runs `sql` on a shared connection, opened on first use |
| `conn.query(sql, parameters)` | Runs one or more statements and resolves to the result of the last one. Calls made together run in order |
| `conn.addFile(name, data)`, `conn.removeFile(name)` | Makes data of the page readable under the returned URL. Of a `File` or `Blob`, only the ranges that a query needs are read |
| `conn.register(name, rows)`, `conn.unregister(name)` | Makes [an array of objects](node.md#javascript-data-as-tables) a temporary view |
| `conn.close()` | Terminates the worker. A running statement rejects with SQLSTATE `08003` |

A failed statement rejects with a `QueryError` that has `message`, `sqlstate`, `line`, and `column`, and the connection stays usable. If the engine itself fails, such as when it runs out of address space, the statement rejects with SQLSTATE `08006` and the connection is closed.

Compared with the Node.js package, there are no transactions, no `interrupt()`, and no `AbortSignal`: the worker can't receive a message while it computes, so `close()` is the way to stop a statement.

### Options

| Option | Default | Description |
|---|---|---|
| `module` | in the package | URL of the module, or a compiled `WebAssembly.Module` to share between connections. The package exports the file as `iceblood-wasm/iceblood.wasm` |
| `memory` | `2000` | Megabytes that a query may hold before it spills |
| `cacheMemory` | `500` | Megabytes of `memory` for the block cache |
| `connections` | `6` | Maximum concurrent requests. Browsers open at most 6 connections to an HTTP/1.1 host such as S3 |
| `folder` | none | Object-store or HTTP URL to resolve table names in, as with `--folder` |
| `bigint` | `true` | `false` returns `BIGINT` and `HUGEINT` as numbers |
| `jspi` | detected | Use JSPI (see [Browser support](#browser-support)) |

## Build from source

The module needs Blood 0.0.22: the wasm32 target of 0.0.19, which the rest of the repository is pinned to, can't compile the engine. The script builds a copy of the working tree, since `package.lock` differs between the two versions.

```sh
tests/wasm/all.sh --no-check   # writes apps/web/js/iceblood.wasm; without --no-check, also tests it in Chromium
python3 -m http.server -d apps/web/js 8000   # then open http://localhost:8000 for the demo page
```

Linking needs `wasm-ld` (tested with LLVM 18). `index.html` is a demo page that queries local files or a REST catalog.

### Without npm and Arrow

The files in `apps/web/js` work without a bundler and without `apache-arrow`. Serve `iceblood.js`, `errors.js`, `worker.js`, `session.js`, `host.js`, and `iceblood.wasm` from one directory.

```js
import { Client } from './iceblood.js'

const db = await Client.open({ memory: 1000, cache: 200 })   // the options above, with `cache` and `suspend` for `cacheMemory` and `jspi`
const { names, types, rows } = await db.show('SELECT * FROM orders', 100)   // first 100 rows as text
const { arrow, stats } = await db.query('SELECT * FROM orders')             // Arrow IPC stream as a Uint8Array, and { requests, bytes, rows, types }
```

`Session` of `session.js`, with the same methods, runs in the calling thread for pages that have a worker of their own.

## CORS

Requests go directly from the page to the catalog and the object store, so both must allow the page's origin.

- **Methods and headers**: Allow `GET`, `HEAD`, and `POST` (OAuth2 and remote signing), and the request headers `authorization`, `range`, `if-match`, `if-none-match`, and S3's `x-amz-*` (`*` in an S3 CORS rule).
- **Exposed headers**: Expose `ETag`, `Content-Range`, and `Accept-Ranges`. Without `ETag`, files that change between requests are not detected.
- **Google Cloud Storage**: Buckets without CORS rules, which most public ones are, need no setup. After a refused request the page reads that bucket through the JSON API, which allows every origin.
- **Failures**: Browsers don't say why a request was blocked. A CORS refusal shows up as a failed connection; the reason is in the browser's console.

> [!WARNING]
> Credentials in `ATTACH` and `CREATE SECRET` are readable by every script on the page. Use a catalog that vends short-lived storage credentials, and a user's own token rather than a shared secret.

## Browser support

The engine waits for the network synchronously. With [JavaScript Promise Integration](https://github.com/WebAssembly/js-promise-integration) (JSPI) the browser suspends the module meanwhile and requests run concurrently. Without JSPI, requests are synchronous `XMLHttpRequest`s in the worker, one at a time: same answers, about three times slower on cold queries. WebAssembly SIMD is required.

The package is tested in Chromium 159 and Firefox 162, not in Safari.

## Notebook

[The notebook](notebook.md) runs in the browser as two modules: the window, drawn on a canvas, and the engine in a worker. `apps/notebook/web/build.sh` writes it as static files, for any web server and any path, with a sample notebook over a public Iceberg table of 1.29 billion taxi rides:

```sh
apps/notebook/web/build.sh dist/demo   # needs Blood 0.0.22 too, as above
```

- **Response headers**: None are required beyond the usual content types; the modules have one thread each, so the page needs no cross-origin isolation.
- **Sample**: `sample.json` names the notebook that opens and the statements that run before it, such as `ATTACH` or `CREATE TEMP VIEW`. Its cells run when they first scroll into view, so opening the page doesn't download what the whole notebook reads.
- **Results**: As on the desktop, the window fetches blocks of a result as Arrow record batches from the worker, which keeps the whole result.
- **Stop**: Ends the worker and starts another one, without the session's variables and temporary tables. Results that were only partly in the window keep their first 10,000 rows.
- **Own files**: *Open file* in the sidebar, or a drop on the page, makes a temporary view of a Parquet, CSV, or JSON file, named after it. The engine reads ranges of the file in the browser; nothing is uploaded.
- **Links**: *Copy link* in a cell's menu copies an address with the cell and what it reads, as `#sql=` and percent-encoded text, which servers don't see. `?sql=` works too. The page then opens with these cells instead of the sample notebook, after the statements of `sample.json`, and runs them.
- **Not available**: Notebook files, version history, export, and changes to a catalog. Edits are lost when the page closes.

## Performance

TPC-H and TPC-DS at SF1 in headless Chromium (iceblood 5660047) against DuckDB-Wasm 1.33.1-dev57.0 (`eh` bundle), 2026-12-24, on a 4-core machine with a local HTTP server. iceblood reads Iceberg tables and DuckDB-Wasm one Parquet file per table; answers match native DuckDB 2.0.1. Totals over all queries, without loading either module:

| Suite | iceblood | DuckDB-Wasm | Speedup (geometric mean) | Data read (iceblood / DuckDB-Wasm) |
|---|---:|---:|---:|---:|
| TPC-H cold | 14.3 s | 35.2 s | 2.5x | 0.94 GB / 3.22 GB |
| TPC-H warm | 3.2 s | 10.5 s | 3.4x | |
| TPC-DS cold | 51.6 s | 170.6 s | 3.2x | 1.94 GB / 12.38 GB |
| TPC-DS warm | 10.2 s | 34.4 s | 3.0x | |

iceblood is faster on all queries except TPC-DS Q41 and Q66 warm. A later build (#467) takes 89 ms for Q66, DuckDB-Wasm 187 ms; Q41 takes 28 ms and 22 ms.

- **Cold**: a new session per query and 30 ms per request, without a bandwidth limit, which favors DuckDB-Wasm: by default it downloads whole files. Its range requests go out one after another, which takes TPC-H Q1 from about 2 s to 14.9 s. `LOAD parquet`, which it fetches over the network, is not counted.
- **Warm**: best of two runs in one session.
- **Against native**: warm TPC-H takes about twice as long as the native binary with `--workers 1`.

See [tests/wasm](../tests/wasm/README.md) to reproduce.

## Current limitations

- **Read-only**: Statements that write tables or files fail with SQLSTATE `25006`.
- **Single-threaded**: One session uses one core; [Blood can't build threaded modules yet](research/wasm-threads.md). Open several clients for concurrent queries; they don't share a cache.
- **Memory**: A module can address 4 GB, which has to hold query state, the cache, and spilled data: spill files are kept in memory. Queries whose state exceeds that fail.
- **Results**: A result is returned whole rather than streamed.
- **Profiles**: `EXPLAIN ANALYZE` shows rows, bytes, requests, and network waits, but 0 ms for steps: Blood's `std.perf.now_ns()` returns 0 in WebAssembly.
- **Environment**: There is no local file system, environment variables, or `init.sql`. The session time zone is UTC.
