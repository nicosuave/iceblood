// What a statement answers with.
import * as arrow from 'apache-arrow'
import { cells, put } from './values.js'

/**
 * The rows of a statement. They come from the engine as they are read, and are read once: iteration gives the next rows, and the
 * methods all that are left.
 */
export class Result {
  #source
  #bigint
  #rows
  #at = 0

  /** `source` gives the record batches: `next()` the next one or undefined, and `cancel()`. */
  constructor(source, { schema = new arrow.Schema([]), types = [], rowCount = null, bigint = true } = {}) {
    this.#source = source
    this.#bigint = bigint
    /** The Arrow schema. */
    this.schema = schema
    /** The SQL types of the columns. */
    this.types = types
    this.columns = schema.fields.map((f) => f.name)
    /** The rows of the whole result, or null for a statement without one. */
    this.rowCount = rowCount
  }

  /** The next batch, or undefined after the last. */
  #next() {
    return this.#source?.next()
  }

  #cells(batch) {
    return batch.data.children.map((c, i) => cells(c, this.#bigint, this.types[i]))
  }

  #objects(batch) {
    const columns = this.#cells(batch)
    const names = this.columns
    return Array.from({ length: batch.numRows }, (_, i) => {
      const row = {}
      for (let c = 0; c < names.length; c++) put(row, names[c], columns[c][i])
      return row
    })
  }

  /** An array of objects. Of columns with the same name, the last one is in them. */
  async rows() {
    const parts = this.#rows ? [this.#rows.slice(this.#at)] : []
    this.#rows = undefined
    for (let batch; (batch = await this.#next()); ) parts.push(this.#objects(batch))
    return parts.flat()
  }

  /** An array of arrays, one of each row. */
  async values() {
    const parts = []
    for await (const batch of this.batches()) {
      const columns = this.#cells(batch)
      parts.push(Array.from({ length: batch.numRows }, (_, i) => columns.map((c) => c[i])))
    }
    return parts.flat()
  }

  /** The next row, or undefined after the last. */
  async first() {
    while (!this.#rows || this.#at === this.#rows.length) {
      const batch = await this.#next()
      if (!batch) return undefined
      this.#rows = this.#objects(batch)
      this.#at = 0
    }
    return this.#rows[this.#at++]
  }

  /** An apache-arrow Table. */
  async arrow() {
    const batches = []
    for await (const batch of this.batches()) batches.push(batch)
    return new arrow.Table(this.schema, batches)
  }

  /** The record batches one after another, for results larger than memory. Leaving the loop cancels the rest. */
  async *batches() {
    if (this.#rows && this.#at < this.#rows.length) throw new TypeError('the result was read in part as rows')
    let done = false
    try {
      for (let batch; (batch = await this.#next()); ) yield batch
      done = true
    } finally {
      if (!done) await this.cancel()
    }
  }

  /** The rows one after another. Leaving the loop cancels the rest. */
  async *[Symbol.asyncIterator]() {
    let done = false
    try {
      for (let row; (row = await this.first()); ) yield row
      done = true
    } finally {
      if (!done) await this.cancel()
    }
  }

  /** Gives up the rows that weren't read. */
  async cancel() {
    this.#rows = undefined
    await this.#source?.cancel()
    this.#source = undefined
  }
}
