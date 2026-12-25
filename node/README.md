# iceblood

SQL over [Apache Iceberg](https://iceberg.apache.org) tables and Parquet, CSV, and JSON files from Node.js, with rows as objects or Arrow.
The [iceblood](https://github.com/nicosuave/iceblood) engine is part of the package.

```js
import { connect, query } from 'iceblood'

const events = await query("SELECT * FROM 's3://bucket/events/*.parquet' LIMIT 10")
console.table(await events.rows())

const conn = await connect()
await conn.query("ATTACH 'warehouse' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog', TOKEN getenv('TOKEN'))")
for await (const order of await conn.query('SELECT * FROM prod.shop.orders WHERE id > ?', [100])) console.log(order.id, order.total)
await conn.close()
```

See the [documentation](https://github.com/nicosuave/iceblood/blob/main/docs/node.md).
