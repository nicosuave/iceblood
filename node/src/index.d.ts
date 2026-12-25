import type { Parameter, Result, Row } from './types.js'

export { QueryError, Result, type Interval, type Parameter, type Row, type Value } from './types.js'

export interface ConnectOptions {
  /** A directory or object-store URL of tables, instead of a catalog. */
  folder?: string
  /** The startup file, by default `~/.iceblood/init.sql`, or false for none. */
  init?: string | false
  /** The namespace of unqualified table names. */
  namespace?: string
  /** Worker threads, by default one for each core. */
  workers?: number
  /** MB that a query may hold before it spills, by default 80% of RAM. */
  memory?: number
  /** MB of the data cache, by default 25% of RAM. */
  cacheMemory?: number
  /** The directory of the disk cache, which is off by default. */
  diskCache?: string
  /** MB of the disk cache. */
  diskCacheSize?: number
  /** The directory of spilled data. */
  temp?: string
  /** The engine's environment variables, instead of this process's. */
  env?: Record<string, string | undefined>
  /** false gives BIGINT and HUGEINT as numbers, and a RangeError for a value past `Number.MAX_SAFE_INTEGER`. */
  bigint?: boolean
}

export interface QueryOptions {
  /** Cancels the statement, or the rows of it that weren't read yet. The calls reject with the signal's reason. */
  signal?: AbortSignal
}

/** A session: attached catalogs, `USE`, settings, temporary tables and an open transaction are its own. Statements run one at a time, in order. */
export class Connection implements AsyncDisposable {
  private constructor()
  readonly version: string
  readonly closed: boolean
  readonly inTransaction: boolean
  /** Runs one or several statements with semicolons between them, and returns the result of the last one, which also takes the parameters. */
  query<T = Row>(sql: string, parameters?: readonly Parameter[], options?: QueryOptions): Promise<Result<T>>
  /** Cancels the running statement. */
  interrupt(): void
  begin(): Promise<void>
  /** Commits the open transaction, if there is one. */
  commit(): Promise<void>
  /** Rolls back the open transaction, if there is one. */
  rollback(): Promise<void>
  /** Runs `work` in a transaction, which commits at the end and rolls back if `work` throws. */
  transaction<T>(work: (connection: Connection) => T | Promise<T>): Promise<T>
  /** Makes an array of objects a temporary view. The rows are copied. */
  register(name: string, rows: readonly object[]): Promise<void>
  unregister(name: string): Promise<void>
  /** Ends the session: a running statement is cancelled and an open transaction rolled back. */
  close(): Promise<void>
  [Symbol.asyncDispose](): Promise<void>
}

/** Starts an engine and connects to it. Without options it has the catalogs of `~/.iceblood/init.sql`. */
export function connect(options?: ConnectOptions): Promise<Connection>

/** The connection of `query`, made when it is first needed, and again after it was closed. */
export function defaultConnection(): Promise<Connection>

/** Runs `sql` on the default connection. */
export function query<T = Row>(sql: string, parameters?: readonly Parameter[], options?: QueryOptions): Promise<Result<T>>

declare const iceblood: { connect: typeof connect; defaultConnection: typeof defaultConnection; query: typeof query }
export default iceblood
