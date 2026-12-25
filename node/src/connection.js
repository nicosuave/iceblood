// Connections: a session with the engine, in a process of its own.
import { mkdtemp, rm } from 'node:fs/promises'
import { rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import * as arrow from 'apache-arrow'
import { Engine, closed } from './engine.js'
import { CANCELLED, LOST, QueryError } from './errors.js'
import { columnsOf, writeRows } from './register.js'
import { Result } from './result.js'
import { encode } from './values.js'

const OPTIONS = {
  folder: '--folder',
  init: '--init',
  namespace: '--namespace',
  workers: '--workers',
  memory: '--memory',
  cacheMemory: '--cache-memory',
  diskCache: '--disk-cache',
  diskCacheSize: '--disk-cache-size',
  temp: '--temp',
}

const quoted = (text, mark) => mark + text.replaceAll(mark, mark + mark) + mark

/** Folders of connections that nobody closed. */
const folders = new Set()
process.once('exit', () => {
  for (const f of folders) rmSync(f, { recursive: true, force: true })
})

/** Ends the engine of a connection that was dropped without `close`. */
const dropped = new FinalizationRegistry((engine) => engine.close())

/** The rest of a reply, on their way from the engine or kept until someone reads them. */
class Rows {
  kept = []
  open = true
  error

  constructor(connection, id, end) {
    this.connection = connection
    this.id = id
    /** Called once, when the reply is over. */
    this.end = end
  }

  next() {
    return this.connection._next(this)
  }

  cancel() {
    return this.connection._cancel(this)
  }
}

/** Runs one statement at a time. Calls made together run in order. */
export class Connection {
  #engine
  #bigint
  #last = Promise.resolve()
  #id = 0
  /** The Rows that the engine is sending. */
  #sending
  #inTransaction = false
  #folder
  #registered = new Map()

  static async open({ env, bigint = true, ...given } = {}) {
    const options = []
    for (const [name, value] of Object.entries(given)) {
      if (!OPTIONS[name]) throw new TypeError(`there is no option ${name}`)
      if (value == null) continue
      if (name === 'init' && value === false) options.push('--no-init')
      else options.push(OPTIONS[name], String(value))
    }
    const c = new Connection()
    c.#engine = await Engine.start(options, env)
    c.#bigint = bigint
    dropped.register(c, c.#engine, c)
    return c
  }

  /** Runs `work` after everything that was asked for before, while Node stays alive. */
  #turn(work) {
    const run = async () => {
      if (!this.#engine.usable) throw closed()
      const release = this.#engine.hold()
      try {
        return await work()
      } finally {
        release()
      }
    }
    const mine = this.#last.then(run)
    this.#last = mine.catch(() => {})
    return mine
  }

  // ---- Statements ----

  /**
   * Runs `sql`, one or several statements with semicolons between them, and returns the Result of the last one. `parameters` are
   * the values of `?` or `$1`, `$2` in it. `signal` is an AbortSignal, which cancels the statement or the rows that are left.
   */
  async query(sql, parameters, { signal } = {}) {
    if (typeof sql !== 'string') throw new TypeError('the SQL is a string')
    const values = encode(parameters)
    signal?.throwIfAborted()
    let begun = false
    const answer = this.#turn(async () => {
      signal?.throwIfAborted()
      begun = true
      await this.#settle()
      signal?.throwIfAborted()
      const id = ++this.#id
      this.#engine.ask(id, sql, values)
      const stop = () => this.#engine.stop(id)
      signal?.addEventListener('abort', stop)
      const rows = new Rows(this, id, () => signal?.removeEventListener('abort', stop))
      // What was aborted fails with the signal's reason, as fetch does.
      rows.why = (e) => (signal?.aborted && e.sqlstate === CANCELLED ? signal.reason : e)
      try {
        return await this.#begin(rows)
      } catch (e) {
        rows.end()
        throw rows.why(e)
      }
    })
    if (!signal) return answer
    // One that waits for its turn doesn't have to be there to be aborted.
    let leave
    const left = new Promise((_, reject) => {
      leave = () => begun || reject(signal.reason)
      signal.addEventListener('abort', leave)
    })
    return Promise.race([answer, left]).finally(() => signal.removeEventListener('abort', leave))
  }

  /** Reads the start of a reply. */
  async #begin(rows) {
    const head = await this.#engine.readJson()
    this.#inTransaction = head.transaction
    if (head.error) throw new QueryError(head.error)
    if (!head.types) {
      rows.end()
      return new Result()
    }
    rows.schema = await this.#engine.readFrame()
    if (!rows.schema) throw (await this.#finish()) ?? new QueryError({ message: 'the engine sent no schema', sqlstate: LOST })
    this.#sending = rows
    const { schema } = arrow.RecordBatchReader.from([rows.schema]).open()
    return new Result(rows, { schema, types: head.types, rowCount: head.rows, bigint: this.#bigint })
  }

  /** Reads the end of a reply, after its last row. Returns what kept the engine from sending the others, if anything. */
  async #finish() {
    const { error } = await this.#engine.readJson()
    return error && new QueryError(error)
  }

  /** The next batch of `rows` from the engine, or undefined after the last. */
  async #receive(rows) {
    try {
      const frame = await this.#engine.readFrame()
      if (frame) return arrow.RecordBatchReader.from([rows.schema, frame]).next().value
      const error = await this.#finish()
      if (error) throw error
    } catch (e) {
      rows.error = rows.why(e)
    }
    this.#sending = undefined
    rows.open = false
    rows.end()
    return undefined
  }

  /** Makes way for the next statement: keeps the rows that are left of the last one. */
  async #settle() {
    const rows = this.#sending
    if (!rows) return
    for (let batch; (batch = await this.#receive(rows)); ) rows.kept.push(batch)
    if (!this.#engine.usable) throw closed()
  }

  async #drain(rows) {
    this.#engine.stop(rows.id)
    while (await this.#engine.readFrame());
    await this.#finish()
    this.#sending = undefined
    rows.end()
  }

  async _next(rows) {
    if (rows.kept.length === 0 && rows.open) {
      const batch = await this.#turn(async () => (rows.kept.length === 0 && rows.open ? this.#receive(rows) : undefined))
      if (batch) return batch
    }
    if (rows.kept.length > 0) return rows.kept.shift()
    if (rows.error) throw rows.error
    return undefined
  }

  async _cancel(rows) {
    if (rows.open && this.#engine.usable) {
      await this.#turn(async () => {
        if (rows.open) await this.#drain(rows)
      })
    }
    rows.open = false
    rows.kept = []
  }

  /** Cancels the running statement, which rejects with SQLSTATE 57014. */
  interrupt() {
    this.#engine.stop(this.#id)
  }

  // ---- Transactions ----

  get inTransaction() {
    return this.#inTransaction
  }

  async begin() {
    await this.query('BEGIN')
  }

  /** Commits the open transaction, if there is one. Outside of one each statement commits by itself. */
  async commit() {
    if (this.#inTransaction) await this.query('COMMIT')
  }

  async rollback() {
    if (this.#inTransaction) await this.query('ROLLBACK')
  }

  /** Runs `work` in a transaction, which commits when it is done and rolls back if it throws. Returns what `work` returns. */
  async transaction(work) {
    await this.begin()
    let made
    try {
      made = await work(this)
    } catch (e) {
      // The first error is the one to tell.
      if (this.#engine.usable) await this.rollback().catch(() => {})
      throw e
    }
    await this.commit()
    return made
  }

  // ---- Rows from JavaScript ----

  /** Makes `rows`, an array of objects, a temporary view. They are written to a temporary file, so later changes aren't seen. */
  async register(name, rows) {
    const columns = columnsOf(rows)
    if (!this.#engine.usable) throw closed()
    if (!this.#folder) {
      this.#folder = mkdtemp(join(tmpdir(), 'iceblood-node-'))
      folders.add(await this.#folder)
    }
    const path = join(await this.#folder, `${this.#registered.size}-${process.hrtime.bigint()}.ndjson`)
    await writeRows(path, rows)
    const types = Array.from(columns, ([c, type]) => `${quoted(c, "'")}: ${quoted(type, "'")}`).join(', ')
    const file = quoted(path.replaceAll('\\', '/'), "'")
    await this.query(`CREATE OR REPLACE TEMP VIEW ${quoted(name, '"')} AS SELECT * FROM read_json(${file}, format = 'newline_delimited', columns = {${types}})`)
    await this.#forget(name)
    this.#registered.set(name, path)
  }

  async unregister(name) {
    await this.query(`DROP VIEW IF EXISTS ${quoted(name, '"')}`)
    await this.#forget(name)
  }

  async #forget(name) {
    const path = this.#registered.get(name)
    this.#registered.delete(name)
    if (path) await rm(path, { force: true })
  }

  // ---- The connection ----

  get version() {
    return this.#engine.version
  }

  get closed() {
    return !this.#engine.usable
  }

  /** Ends the session. A running statement is cancelled, an open transaction rolled back, and rows that weren't read are lost. */
  async close() {
    dropped.unregister(this)
    this.#inTransaction = false
    await this.#engine.close()
    if (this.#folder) {
      const folder = await this.#folder
      await rm(folder, { recursive: true, force: true })
      folders.delete(folder)
    }
  }

  async [Symbol.asyncDispose]() {
    await this.close()
  }
}
