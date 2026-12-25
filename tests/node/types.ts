// Compiled, not run: what index.d.ts has to allow, and to refuse.
import iceblood, { connect, query, QueryError, type Connection, type Result } from 'iceblood'
import type { RecordBatch, Table } from 'apache-arrow'

interface Order {
  id: bigint
  total: string
}

export async function use(): Promise<void> {
  await using conn: Connection = await connect({ folder: 's3://bucket/warehouse', init: false, memory: 8000, bigint: false })
  const orders: Result<Order> = await conn.query<Order>('SELECT id, total FROM orders WHERE at > ? AND id > ?', [new Date(), 1n], { signal: AbortSignal.timeout(1000) })
  for await (const { id, total } of orders) console.log(id + 1n, total.length)
  const rows: Order[] = await orders.rows()
  const table: Table = await (await query('SELECT 1')).arrow()
  for await (const batch of (await iceblood.query('SELECT 1')).batches()) ((b: RecordBatch) => b.numRows)(batch)
  const n: number = await conn.transaction(async (c) => (await c.query('SELECT 1')).rowCount ?? rows.length + table.numRows)
  await conn.register('updates', rows)
  // @ts-expect-error: not a parameter
  await conn.query('SELECT ?', [{ n }])
  // @ts-expect-error: not an option
  await connect({ cache_memory: 5 })
  try {
    await conn.query('SELECT nope')
  } catch (e) {
    if (e instanceof QueryError) console.log(e.sqlstate.length, e.line)
  }
}
