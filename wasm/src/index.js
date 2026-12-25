// SQL over Apache Iceberg tables and Parquet files in a web page. index.d.ts describes everything here.
import { Connection } from './connection.js'

export { Connection } from './connection.js'
export { QueryError } from './iceblood.js'
export { Result } from './result.js'

/** Starts an engine in a worker and connects to it. */
export const connect = (options) => Connection.open(options)

let shared

/** The connection of `query`, made when it is first needed, and again after it was closed. */
export async function defaultConnection() {
  const mine = shared
  const c = await mine?.catch(() => {})
  if (c && !c.closed) return c
  if (shared === mine) shared = connect()
  return shared
}

/** Runs `sql` on the default connection and returns its Result. */
export async function query(sql, parameters) {
  return (await defaultConnection()).query(sql, parameters)
}

export default { connect, defaultConnection, query }
