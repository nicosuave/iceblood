// Compiled, not run: what index.d.ts has to allow, and to refuse.
import iceblood, { connect, query, QueryError, type Connection, type Result } from 'iceblood-wasm'
import type { RecordBatch, Table } from 'apache-arrow'

export async function use(file: File, module: WebAssembly.Module): Promise<void> {
  await using conn: Connection = await connect({ module, folder: 's3://bucket/warehouse', memory: 1000, cacheMemory: 200, jspi: false, bigint: false })
  const url: string = await conn.addFile(file.name, file)
  const orders: Result<{ id: bigint }> = await conn.query<{ id: bigint }>(`SELECT id FROM '${url}' WHERE at > ? AND id > ?`, [new Date(), 1n])
  for await (const { id } of orders) console.log(id + 1n)
  const table: Table = await (await query('SELECT 1')).arrow()
  for await (const batch of (await iceblood.query('SELECT 1')).batches()) ((b: RecordBatch) => b.numRows)(batch)
  await conn.register('updates', [{ n: table.numRows }])
  // @ts-expect-error: not a parameter
  await conn.query('SELECT ?', [{ url }])
  // @ts-expect-error: not an option here
  await connect({ workers: 5 })
  try {
    await conn.query('SELECT nope')
  } catch (e) {
    if (e instanceof QueryError) console.log(e.sqlstate.length, e.line)
  }
}
