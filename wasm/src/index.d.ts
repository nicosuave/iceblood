/// <reference lib="esnext.disposable" />
import type { Parameter, Result, Row } from './types.js'

export { QueryError, Result, type Interval, type Parameter, type Row, type Value } from './types.js'

export interface ConnectOptions {
  /** The engine's module or its URL, by default the one in this package. A compiled module can be shared between connections. */
  module?: WebAssembly.Module | URL | string
  /** An object-store or HTTP URL of tables, instead of a catalog. */
  folder?: string
  /** MB that a query may hold before it spills, by default 2000. The engine can address 4096 in all, spilled data included. */
  memory?: number
  /** MB of `memory` for the data cache, by default 500. */
  cacheMemory?: number
  /** The most requests at once, by default 6, which is what browsers open to an HTTP/1.1 server. */
  connections?: number
  /** Whether to use JavaScript Promise Integration, by default if the browser has it. */
  jspi?: boolean
  /** false gives BIGINT and HUGEINT as numbers, and a RangeError for a value past `Number.MAX_SAFE_INTEGER`. */
  bigint?: boolean
}

/** A session: attached catalogs, `USE`, settings and temporary views are its own. Statements run one at a time, in order. */
export class Connection implements AsyncDisposable {
  private constructor()
  readonly closed: boolean
  /** Runs one or several statements with semicolons between them, and returns the result of the last one, which also takes the parameters. */
  query<T = Row>(sql: string, parameters?: readonly Parameter[]): Promise<Result<T>>
  /** Makes data of the page readable in SQL under the URL that this returns. Of a File or Blob, only the parts that a query needs are read. */
  addFile(name: string, data: Blob | ArrayBuffer | ArrayBufferView): Promise<string>
  removeFile(name: string): Promise<void>
  /** Makes an array of objects a temporary view. The rows are copied. */
  register(name: string, rows: readonly object[]): Promise<void>
  unregister(name: string): Promise<void>
  /** Ends the worker. A running statement rejects. */
  close(): Promise<void>
  [Symbol.asyncDispose](): Promise<void>
}

/** Starts an engine in a worker and connects to it. */
export function connect(options?: ConnectOptions): Promise<Connection>

/** The connection of `query`, made when it is first needed, and again after it was closed. */
export function defaultConnection(): Promise<Connection>

/** Runs `sql` on the default connection. */
export function query<T = Row>(sql: string, parameters?: readonly Parameter[]): Promise<Result<T>>

declare const iceblood: { connect: typeof connect; defaultConnection: typeof defaultConnection; query: typeof query }
export default iceblood
