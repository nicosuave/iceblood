# iceblood-wasm

SQL over [Apache Iceberg](https://iceberg.apache.org) tables and Parquet, CSV, and JSON files in a web page, without a server. The
[iceblood](https://github.com/nicosuave/iceblood) engine runs as WebAssembly in a worker and returns rows as objects or Arrow.

```js
import { connect } from 'iceblood-wasm'

const conn = await connect()
await conn.query("ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog', TOKEN '...')")
const orders = await conn.query('SELECT status, count(*) AS n FROM prod.shop.orders WHERE id > ? GROUP BY status', [100])
console.table(await orders.rows())

const url = await conn.addFile('events.parquet', file)   // a File from an <input>, read in ranges
for await (const row of await conn.query(`SELECT * FROM '${url}' LIMIT 10`)) console.log(row)
```

With Vite, exclude the package from pre-bundling, which would separate it from its worker and module:

```js
// vite.config.js
export default { optimizeDeps: { exclude: ['iceblood-wasm'] } }
```

Tables are read-only, and catalogs and object stores have to allow the page's origin (CORS). See the
[documentation](https://github.com/nicosuave/iceblood/blob/main/docs/webassembly.md).

In Node.js, use [`iceblood`](https://www.npmjs.com/package/iceblood), the native engine.
