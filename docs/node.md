# Node.js

The `iceblood` package runs the engine from Node.js and returns results as objects, arrays, or Arrow tables. It includes TypeScript types.

```js
import { query } from 'iceblood'

const result = await query('SELECT region, sum(total) AS total FROM shop.orders GROUP BY region')
console.table(await result.rows())
```

To run the engine in a web page instead, use the [`iceblood-wasm` package](webassembly.md), which has the same API. It has no local file system, writes no tables, and runs on one core; this package has none of these limits.

## Installation

```sh
npm install iceblood
```

The package requires Node.js 20.19 or later, and depends on [`apache-arrow`](https://www.npmjs.com/package/apache-arrow). It is an ES module, which CommonJS can `require`. The engine is a prebuilt program, without a native addon or an install script. `npx iceblood` runs the [`iceblood` command](cli.md).

| Platform | Requirements |
| --- | --- |
| Linux x86-64 | glibc 2.34 or later, a CPU with AVX2 |
| Linux ARM64 | glibc 2.34 or later |
| macOS | Apple Silicon, macOS 15 or later |
| Windows x86-64 | a CPU with AVX2 |

To install from a [source build](getting-started.md#build-from-source) instead, pack the client and the engine for your system:

```sh
node node/build.mjs ./iceblood
npm install dist/iceblood-*.tgz
```

To work on the package itself, run `npm install` in `node/` and set `ICEBLOOD_BINARY` to the engine.

## Connections

`query` uses a shared connection with the catalogs of `~/.iceblood/init.sql`. `connect` opens another one:

```js
import { connect } from 'iceblood'

const conn = await connect()                                               // catalogs of ~/.iceblood/init.sql
await conn.query("ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog', TOKEN getenv('TOKEN'))")
await conn.query("ATTACH 'https://analytics.example.com' AS srv (TYPE iceblood, TOKEN getenv('SERVER_TOKEN'))")
await conn.query('USE prod.shop')
const orders = await (await conn.query('SELECT * FROM orders WHERE id > ?', [100])).rows()
await conn.close()

const lake = await connect({ folder: 's3://bucket/warehouse', memory: 8000 })   // a folder of tables, without a catalog
```

| Option | Default | Description |
|---|---|---|
| `folder` | none | Directory or object-store URL of tables, as with [`--folder`](storage.md#table-name-resolution-and---folder-mode) |
| `init` | `~/.iceblood/init.sql` | Startup file, or `false` for none |
| `namespace` | from `USE` | Namespace of unqualified table names |
| `workers` | available cores | Worker threads |
| `memory`, `cacheMemory` | 80% and 25% of RAM | [Memory limit](performance.md#memory) and data cache, in MB |
| `diskCache`, `diskCacheSize` | off, `10000` | Directory and size in MB of the [disk cache](performance.md#local-disk-cache---disk-cache) |
| `temp` | system temp dir | Directory of spilled data |
| `env` | `process.env` | Environment variables of the engine, such as storage credentials |
| `bigint` | `true` | `false` returns `BIGINT` and `HUGEINT` as numbers (see [Types](#types)) |

- **Isolation**: Each connection is an engine process of its own, with its own session and cache. If a query crashes the engine, the query rejects with SQLSTATE `08006`, the connection is closed, and the Node.js process is unaffected.
- **Concurrency**: Queries run outside of the event loop. A connection runs one statement at a time, and calls made together run in order. For parallel queries open several connections, and divide `memory` and `workers` among them.
- **Lifetime**: An idle connection doesn't keep the process running. `close()` ends the engine, as does `await using conn = await connect()` at the end of its block.

## Results

`query(sql, parameters, options)` runs one or more statements and resolves to the result of the last one.

| Member | Returns |
|---|---|
| `await rows()` | Array of objects. If columns share a name, the last one wins |
| `await values()` | Array of arrays, in the order of `columns` |
| `await first()` | The next row, or `undefined` after the last |
| `for await (const row of result)` | Rows one at a time, for results larger than memory |
| `await arrow()` | `Table` of `apache-arrow` |
| `for await (const batch of result.batches())` | `RecordBatch`es of up to 65,536 rows |
| `columns`, `types`, `schema`, `rowCount` | Column names, SQL types, Arrow schema, and number of rows |
| `await cancel()` | Cancels the rows that weren't read. Leaving a `for await` loop does the same |

Rows are read once. If a statement runs before an earlier result is read to the end, the rest of that result is kept in memory.

`arrow()` and `batches()` use the received buffers without conversion, and are the fastest way to read numeric columns.

## Types

| SQL | JavaScript |
|---|---|
| `BOOLEAN`, `VARCHAR`, `JSON`, `UUID` | `boolean`, `string` |
| Integers up to 32 bits, `FLOAT`, `DOUBLE` | `number` |
| `BIGINT`, `UBIGINT`, `HUGEINT` | `bigint`. This includes `count(*)` and `sum` of integers |
| `DECIMAL` | `string`, with all digits of the scale |
| `DATE`, `TIMESTAMP`, `TIMESTAMPTZ` | `Date`, truncated to milliseconds. `DATE` and `TIMESTAMP` are read as UTC |
| `TIME` | `string` |
| `INTERVAL` | `{ months, days, nanoseconds }`, with `nanoseconds` as `bigint` |
| `BLOB`, `GEOMETRY` | `Uint8Array` |
| Lists, `STRUCT`, `MAP` | `Array`, object, `Map` |
| `VARIANT` | By the type of each value, with all integers as `BIGINT`. `arrow()` keeps the [encoded bytes](sql.md#storage-shredding-and-arrow) |

`JSON.stringify` refuses `bigint`. With `connect({ bigint: false })` these types are numbers, and reading a value beyond `Number.MAX_SAFE_INTEGER` rejects with a `RangeError`.

## Parameters

`?` and `$1` take values from an array. They are sent as typed Arrow data, not inserted into the SQL.

```js
await conn.query('SELECT * FROM orders WHERE region = ? AND placed_at >= ?', ['eu', new Date('2026-01-01')])
```

| JavaScript | SQL |
|---|---|
| `number` | `BIGINT` for safe integers, `DOUBLE` otherwise |
| `bigint` | `BIGINT`, or `DECIMAL(38, 0)` past 64 bits |
| `Date` | `TIMESTAMPTZ` |
| `string`, `boolean` | `VARCHAR`, `BOOLEAN` |
| `null`, `undefined` | `NULL` |

Cast text for other types: `?::DECIMAL(9, 2)`, `?::DATE`, `?::UUID`.

## JavaScript data as tables

`register` makes an array of objects a temporary view:

```js
await conn.register('updates', [{ id: 1, total: 9.5 }, { id: 2, total: 12 }])
await conn.query('MERGE INTO orders USING updates ON orders.id = updates.id WHEN MATCHED THEN UPDATE SET total = updates.total')
```

Column types are the narrowest that hold all values: those of [parameters](#parameters), `HUGEINT`, lists, and structs. A column with incompatible types is a `TypeError`. The rows are copied into a temporary file. To load rows, register them and run `INSERT INTO ... SELECT`; an `INSERT` for each row commits a snapshot for each outside a transaction.

## Transactions

Statements commit by themselves unless a [transaction](tables.md#transactions) is open:

```js
await conn.transaction(async () => {     // commits at the end, rolls back if the function throws
  await conn.query('DELETE FROM orders WHERE id = 1')
  await conn.query('INSERT INTO orders SELECT * FROM updates')
})
```

`conn.begin()`, `conn.commit()`, and `conn.rollback()` do the same step by step. A transaction belongs to the connection: statements that other code runs on it meanwhile are part of it.

## Errors and cancellation

A failed statement rejects with a `QueryError` that has `message`, `sqlstate`, `line`, and `column`, as in the WebAssembly module. The connection stays usable.

An `AbortSignal` cancels a statement and the reading of its rows, which reject with the signal's reason:

```js
await conn.query('SELECT ...', [], { signal: AbortSignal.timeout(5000) })
```

`conn.interrupt()` cancels the running statement, which rejects with SQLSTATE `57014`.
