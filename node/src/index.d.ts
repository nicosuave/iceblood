import type { RecordBatch, Schema, Table } from 'apache-arrow'

/** A value that `?` or `$1` can stand for. Integers are sent as BIGINT or HUGEINT, other numbers as DOUBLE, and a Date as TIMESTAMPTZ. */
export type Parameter = string | number | bigint | boolean | Date | null | undefined

export interface Interval {
  months: number
  days: number
  nanoseconds: bigint
}

/** A value of a result. Its type follows from the SQL type of the column; docs/node.md has the table. */
export type Value = string | number | bigint | boolean | Date | Uint8Array | Interval | null | Value[] | Map<Value, Value> | { [field: string]: Value }

export type Row = Record<string, any>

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

/** What the engine refuses or fails at. */
export class QueryError extends Error {
  /** 57014 for a cancelled query, 08006 if the engine ended, 08003 on a closed connection. */
  sqlstate: string
  /** Where in the SQL, counted from 1, if that is known. */
  line?: number
  column?: number
}

/** The rows of a statement, which come from the engine as they are read, once each. */
export class Result<T = Row> implements AsyncIterable<T> {
  private constructor()
  readonly columns: string[]
  /** The SQL types of the columns. */
  readonly types: string[]
  readonly schema: Schema
  /** The rows of the whole result, or null for a statement without one. */
  readonly rowCount: number | null
  /** All rows that are left, as objects. Of columns with the same name, the last one is in them. */
  rows(): Promise<T[]>
  /** All rows as arrays, in the order of `columns`. */
  values(): Promise<Value[][]>
  /** The next row, or undefined after the last. */
  first(): Promise<T | undefined>
  /** An apache-arrow Table. */
  arrow(): Promise<Table>
  /** The record batches one after another, for results larger than memory. Leaving the loop cancels the rest. */
  batches(): AsyncGenerator<RecordBatch, void, undefined>
  /** The rows one after another. Leaving the loop cancels the rest. */
  [Symbol.asyncIterator](): AsyncGenerator<T, void, undefined>
  /** Gives up the rows that weren't read. */
  cancel(): Promise<void>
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
