// Connections: a session with the engine, in a worker of its own.
import * as arrow from 'apache-arrow'
import { Client, LOST } from './iceblood.js'
import { columnsOf, linesOf, quoted, viewOf } from './register.js'
import { Result } from './result.js'
import { encode } from './values.js'

/** The names of `Client.open` for the options, which are named as in the package for Node.js. */
const OPTIONS = { module: 'module', memory: 'memory', cacheMemory: 'cache', connections: 'connections', folder: 'folder', jspi: 'suspend' }

// Iteration and cancel() release results deterministically. Also reclaim abandoned cursors.
const abandoned = typeof FinalizationRegistry === 'function'
  ? new FinalizationRegistry(({ client, cursor }) => client.read(cursor, true).catch(() => {}))
  : undefined

/** Each reply is a separate IPC stream, so earlier batches can be collected as soon as the caller lets go. */
class Batches {
  constructor(stream, client, cursor, lost) {
    this.client = client
    this.cursor = cursor
    this.lost = lost
    if (cursor) abandoned?.register(this, { client, cursor }, this)
    this.reader = arrow.RecordBatchReader.from(stream).open()
    this.schema = this.reader.schema
  }

  async next() {
    const batch = this.reader?.next().value
    if (batch) return batch
    this.reader = undefined
    if (!this.cursor) return undefined
    try {
      const { arrow: stream, more } = await this.client.read(this.cursor, false)
      if (!more) this.release()
      this.reader = arrow.RecordBatchReader.from(stream).open()
      return this.reader.next().value
    } catch (e) {
      if (e.sqlstate === LOST) this.lost()
      await this.cancel().catch(() => {})
      throw e
    }
  }

  release() {
    this.cursor = undefined
    abandoned?.unregister(this)
  }

  async cancel() {
    this.reader = undefined
    const cursor = this.cursor
    this.release()
    if (cursor) await this.client.read(cursor, true)
  }
}

/** Calls made together run in order. */
export class Connection {
  #client
  #bigint
  #closed = false
  #views = 0
  /** The files behind the views of `register`, by the names of the views. */
  #registered = new Map()

  static async open({ bigint = true, ...given } = {}) {
    if (typeof Worker === 'undefined') throw new Error('iceblood-wasm runs in web pages, which have workers: use the package iceblood in Node.js')
    const options = {}
    for (const [name, value] of Object.entries(given)) {
      if (!Object.hasOwn(OPTIONS, name)) throw new TypeError(`there is no option ${name}`)
      if (value != null) options[OPTIONS[name]] = value instanceof URL ? value.href : value
    }
    // The worker would take a relative URL from its own.
    if (typeof options.module === 'string') options.module = new URL(options.module, globalThis.document?.baseURI ?? location.href).href
    const c = new Connection()
    c.#client = await Client.open(options)
    c.#bigint = bigint
    return c
  }

  /**
   * Runs `sql`, one or several statements with semicolons between them, and returns the Result of the last one. `parameters` are
   * the values of `?` or `$1`, `$2` in it.
   */
  async query(sql, parameters, options) {
    if (typeof sql !== 'string') throw new TypeError('the SQL is a string')
    if (options?.signal) throw new TypeError("a statement can't be cancelled in the browser: close() ends it with the connection")
    try {
      const { arrow: stream, stats } = await this.#client.query(sql, encode(parameters), true)
      if (!stats?.types) return new Result()
      const rows = new Batches(stream, this.#client, stats.cursor, () => this.#end())
      return new Result(rows, { schema: rows.schema, types: stats.types, rowCount: stats.rows, bigint: this.#bigint })
    } catch (e) {
      if (e.sqlstate === LOST) this.#end()
      throw e
    }
  }

  // ---- Data of the page ----

  /** Makes a File, a Blob, an ArrayBuffer or a typed array readable in SQL under the URL that this returns. */
  addFile(name, data) {
    return this.#client.addFile(name, data)
  }

  /** Forgets the file of `addFile`. */
  async removeFile(name) {
    await this.#client.removeFile(name)
  }

  /** Makes `rows`, an array of objects, a temporary view. They are copied, so later changes aren't seen. */
  async register(name, rows) {
    const columns = columnsOf(rows)
    const file = `.registered/${++this.#views}.ndjson`
    const url = await this.addFile(file, new Blob(Array.from(linesOf(rows))))
    await this.query(viewOf(name, url, columns))
    await this.#forget(name)
    this.#registered.set(name, file)
  }

  async unregister(name) {
    await this.query(`DROP VIEW IF EXISTS ${quoted(name, '"')}`)
    await this.#forget(name)
  }

  async #forget(name) {
    const file = this.#registered.get(name)
    this.#registered.delete(name)
    if (file) await this.removeFile(file)
  }

  // ---- The connection ----

  get closed() {
    return this.#closed
  }

  #end() {
    this.#closed = true
    this.#client.close()
  }

  /** Ends the worker, and with it a statement that is running, which rejects. */
  async close() {
    this.#end()
  }

  async [Symbol.asyncDispose ?? Symbol.for('Symbol.asyncDispose')]() {
    this.#end()
  }
}
