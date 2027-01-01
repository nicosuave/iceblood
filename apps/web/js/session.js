// The engine as a WebAssembly module, and a session with it in the thread that loads it, which a query keeps busy.
import { LOST, QueryError } from './errors.js'
import { Host, canSuspend } from './host.js'

const MB = 1_000_000
const NOTHING = new Uint8Array()

// A function with 16 locals, which most of the module's have, that counts in `n` how often it gets to call itself:
// (module (global $n (export "n") (mut i32) (i32.const 0)) (func $f (export "f") (local i64 x 16)
//   (global.set $n (i32.add (global.get $n) (i32.const 1))) (call $f) (global.set $n (global.get $n))))
const COUNTER = 'AGFzbQEAAAABBAFgAAADAgEABgYBfwFBAAsHCQIBZgAAAW4DAAoTAREBEH4jAEEBaiQAEAAjACQACw=='

// How many calls the engine may take for nested SQL. A page can't ask for the size of the stack or change it. WebKit's workers have
// room for 230 to 1,090 calls of the counter, depending on how far it has compiled that, and for 420 of the engine's, compiled or not.
// Chromium's have room for 2,900, and the engine's take a little more. Firefox's have room for 4,300, with which the parser's own
// limits come first.
function callsLeft() {
  const counter = new WebAssembly.Instance(new WebAssembly.Module(Uint8Array.from(atob(COUNTER), (c) => c.charCodeAt(0)))).exports
  try {
    counter.f()
  } catch {
    const n = counter.n.value
    return n < 2000 ? 410 : Math.floor(n * 0.9)
  }
}

// Host already made independent copies of these slices before the engine reused its buffers.
function join(rows) {
  const arrow = new Uint8Array(rows.reduce((n, row) => n + row.length, 0))
  let at = 0
  for (const row of rows) {
    arrow.set(row, at)
    at += row.length
  }
  rows.length = 0
  return arrow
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
    s.#handle = s.#lend(folder, (at, n) => s.#exports.web_session(memory * MB, cache * MB, connections, at, n, callsLeft()))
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
        throw this.#stopped(e)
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

  /** Takes back what `addFile` made readable. */
  removeFile(name) {
    this.#host.files.delete(name)
  }

  /**
   * Runs one or several statements with semicolons between them. The last one's answer is `{ arrow, stats }`, where `arrow` is a
   * Uint8Array with an IPC stream, empty for ATTACH and the like. `values` is an IPC stream of one row, whose column k is the last
   * statement's parameter k.
   */
  async query(sql, values = NOTHING, paged = false) {
    const { rows, stats } = await this.#next(sql, 0, values, paged)
    return { arrow: join(rows), stats }
  }

  /** Pull the next Arrow batch, or release the unread result. Serialize against a query suspended in JSPI. */
  read(cursor, cancel) {
    const turn = this.#last.then(() => {
      const answer = (this.#host.answer = { rows: [], error: null })
      let status
      try {
        status = this.#exports.web_read(this.#handle, BigInt(cursor), cancel)
      } catch (e) {
        throw this.#stopped(e)
      }
      if (status < 0) throw new QueryError(answer.error)
      return { arrow: join(answer.rows), more: status > 0 }
    })
    this.#last = turn.catch(() => {})
    return turn
  }

  /**
   * Runs statements as `query` does and returns the last one's first `limit` rows as text: `{ names, types, rows, stats }`. Values are strings as the
   * command prints them, or null, and `stats.rows` counts all rows.
   */
  async show(sql, limit = 1000) {
    const { text, stats } = await this.#next(sql, limit, NOTHING)
    return { names: [], types: [], rows: [], ...text, stats }
  }

  // Calls run one after another.
  #next(sql, most, values, paged = false) {
    const turn = this.#last.then(() => this.#query(sql, most, values, paged))
    this.#last = turn.catch(() => {})
    return turn
  }

  async #query(sql, most, values, paged) {
    const answer = (this.#host.answer = { rows: [], error: null, stats: null, text: null })
    let failed
    try {
      failed = await this.#lend(sql, (at, n) => this.#lend(values, (from, size) => this.#run(this.#handle, at, n, from, size, most, paged)))
    } catch (e) {
      throw this.#stopped(e)
    }
    if (failed) throw new QueryError(answer.error)
    return answer
  }

  // Calls `body` with a copy of a text or of bytes in the module's memory, which is freed when the answer is there.
  #lend(what, body) {
    const bytes = typeof what === 'string' ? new TextEncoder().encode(what) : what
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

  #stopped(e) {
    return new QueryError({ message: `iceblood stopped: ${this.#trap() || e.message}`, sqlstate: LOST }, { cause: e })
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

/** Compiles the module at `url`. */
export async function compile(url = new URL('./iceblood.wasm', import.meta.url)) {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`can't load ${response.url || url}: HTTP status ${response.status}`)
  // Only this type is compiled while it downloads.
  if (/^application\/wasm\s*(;|$)/i.test(response.headers.get('content-type'))) return WebAssembly.compileStreaming(response)
  const bytes = await response.arrayBuffer()
  if (new DataView(bytes).byteLength < 4 || new DataView(bytes).getUint32(0) !== 0x0061736d) throw new Error(`${response.url || url} isn't a WebAssembly module`)
  return WebAssembly.compile(bytes)
}

export { QueryError, canSuspend }
