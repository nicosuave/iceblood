// What the packages for Node.js and for browsers have in common.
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
