// iceblood for web pages. `Client` runs a session in a worker of its own. `Session` runs it in the thread that loads it, which
// a query keeps busy.
import { Host, canSuspend } from './host.js'

const MB = 1_000_000

export class QueryError extends Error {
  constructor({ message, sqlstate, line, column }) {
    super(message)
    this.name = 'QueryError'
    Object.assign(this, { sqlstate, line, column })
  }
}

export class Session {
  #host
  #exports
  #run
  #ask
  #handle
  #last = Promise.resolve()

  /**
   * `module` is a compiled WebAssembly.Module. `memory` is what statements may gather and `cache` what is kept of files that
   * were read, in MB, out of the 4 GB that a module can have. `connections` is the most requests open at once: browsers open
   * 6 to a server that speaks HTTP/1.1, as S3 does. `folder` is a URL to look names of tables up in, instead of in a catalog.
   * `suspend: false` does without JSPI.
   */
  static async open(module, { memory = 2000, cache = 500, connections = 6, folder = '', suspend = canSuspend } = {}) {
    const s = new Session()
    s.#host = new Host(suspend)
    const instance = await WebAssembly.instantiate(module, { env: s.#host.imports() })
    s.#exports = instance.exports
    s.#host.memory = instance.exports.memory
    instance.exports.__wasm_call_ctors?.()
    s.#run = suspend ? WebAssembly.promising(instance.exports.web_run) : instance.exports.web_run
    s.#ask = suspend ? WebAssembly.promising(instance.exports.web_ask) : instance.exports.web_ask
    s.#handle = s.#lend(folder, (at, n) => s.#exports.web_session(memory * MB, cache * MB, connections, at, n))
    if (!s.#handle) throw new QueryError(s.#host.answer.error)
    return s
  }

  /** Has the session answer a notebook's window: `say` gets its messages, each a Uint8Array. */
  attend(say) {
    this.#host.say = say
    this.#exports.web_greet()
  }

  /** Answers a question of the window, which is JSON. */
  ask(json) {
    const turn = this.#last.then(async () => {
      let failed
      try {
        failed = await this.#lend(json, (at, n) => this.#ask(this.#handle, at, n))
      } catch (e) {
        throw new Error(`iceblood stopped: ${this.#trap() || e.message}`, { cause: e })
      }
      if (failed) throw new Error('the session is closed')
    })
    this.#last = turn.catch(() => {})
    return turn
  }

  /** Makes a Blob, an ArrayBuffer or a typed array readable in SQL under the URL that this returns. */
  addFile(name, data) {
    return this.#host.addFile(name, data)
  }

  /** Runs one statement: `{ arrow, stats }`, where `arrow` is a Uint8Array with an IPC stream, empty for ATTACH and the like. */
  async query(sql) {
    const { rows, stats } = await this.#next(sql, 0)
    return { arrow: new Uint8Array(await new Blob(rows).arrayBuffer()), stats }
  }

  /**
   * Runs one statement and returns its first `limit` rows as text: `{ names, types, rows, stats }`. Values are strings as the
   * command prints them, or null, and `stats.rows` counts all rows.
   */
  async show(sql, limit = 1000) {
    const { text, stats } = await this.#next(sql, limit)
    return { names: [], types: [], rows: [], ...text, stats }
  }

  // Statements run one after another.
  #next(sql, most) {
    const turn = this.#last.then(() => this.#query(sql, most))
    this.#last = turn.catch(() => {})
    return turn
  }

  async #query(sql, most) {
    const answer = (this.#host.answer = { rows: [], error: null, stats: null, text: null })
    let failed
    try {
      failed = await this.#lend(sql, (at, n) => this.#run(this.#handle, at, n, most))
    } catch (e) {
      throw new Error(`iceblood stopped: ${this.#trap() || e.message}`, { cause: e })
    }
    if (failed) throw new QueryError(answer.error)
    return answer
  }

  // Calls `body` with a copy of `text` in the module's memory, which is freed when the answer is there.
  #lend(text, body) {
    const bytes = new TextEncoder().encode(text)
    const at = this.#exports.blood_alloc(bytes.length + 1, 16) >>> 0
    if (at === 0) throw new Error('out of memory')
    new Uint8Array(this.#exports.memory.buffer, at, bytes.length).set(bytes)
    const free = (r) => {
      this.#exports.blood_free(at, bytes.length + 1)
      return r
    }
    const r = body(at, bytes.length)
    return r instanceof Promise ? r.then(free) : free(r)
  }

  // What the module's runtime noted of the trap that ended it.
  #trap() {
    const at = this.#exports.__blood_last_trap_ptr?.() >>> 0
    if (!at) return ''
    const v = new DataView(this.#exports.memory.buffer)
    const code = v.getInt32(at, true)
    return code ? `trap ${code}` : ''
  }

  close() {
    this.#exports.web_close_session(this.#handle)
    this.#handle = 0n
  }
}

/** A session in a worker, with the methods of `Session`. */
export class Client {
  #worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' })
  #waiting = new Map()
  #asked = 0

  /** Takes the options of `Session.open`, and as `module` a compiled module or its URL. */
  static async open({ module = new URL('./iceblood.wasm', import.meta.url).href, ...options } = {}) {
    const c = new Client()
    c.#worker.onmessage = ({ data: { id, answer, error } }) => {
      const { resolve, reject } = c.#waiting.get(id)
      c.#waiting.delete(id)
      if (!error) resolve(answer)
      else reject(error.name === 'QueryError' ? new QueryError(error) : new Error(error.message))
    }
    c.#worker.onerror = (e) => c.#fail(e.message ?? 'the worker could not start')
    await c.#ask('open', { module, ...options }).catch((e) => {
      c.close()
      throw e
    })
    return c
  }

  query(sql) {
    return this.#ask('query', sql)
  }

  show(sql, limit) {
    return this.#ask('show', [sql, limit])
  }

  addFile(name, data) {
    return this.#ask('addFile', [name, data])
  }

  /** Ends the worker, and with it a query that is running. */
  close() {
    this.#worker.terminate()
    this.#fail('the session was closed')
  }

  #ask(op, arg) {
    return new Promise((resolve, reject) => {
      this.#waiting.set(++this.#asked, { resolve, reject })
      this.#worker.postMessage({ id: this.#asked, op, arg })
    })
  }

  #fail(why) {
    for (const { reject } of this.#waiting.values()) reject(new Error(why))
    this.#waiting.clear()
  }
}

/** Compiles the module at `url`. */
export function compile(url = new URL('./iceblood.wasm', import.meta.url)) {
  return WebAssembly.compileStreaming(fetch(url))
}

export { canSuspend }
