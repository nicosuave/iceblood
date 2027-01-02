// The engine as a WebAssembly module, and a session with it in the thread that loads it, which a query keeps busy.
import { LOST, QueryError } from './errors.js'
import { Fiber, Host, canSuspend } from './host.js'

const MB = 1_000_000
const NOTHING = new Uint8Array()
// As large as the one that the module has by itself: see tests/wasm/wasm-ld.sh.
const STACK = 32 * 1024 * 1024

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
  #lanes = [] // for the queries of a notebook that go beside each other, the first with the session itself
  #model = 0n // the state that the others take over
  #version = 0
  #starting = new Set() // queries whose lane doesn't have the session yet
  #changes = 0
  #going = new Map() // by the number of a run, how to stop it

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
    const may = (f) => (suspend ? WebAssembly.promising(f) : f)
    s.#run = may(instance.exports.web_run)
    s.#ask = may(instance.exports.web_ask)
    s.#handle = s.#lend(folder, (at, n) => s.#exports.web_session(memory * MB, cache * MB, connections, at, n, callsLeft()))
    if (!s.#handle) throw new QueryError(s.#host.answer.error)
    return s
  }

  /**
   * Has the session answer a notebook's window: `say` gets its messages, each a Uint8Array. Up to `lanes` queries go beside each other
   * where a module can be suspended: while one waits for the network, the others go on.
   */
  attend(say, lanes = 1) {
    const host = this.#host
    host.say = say
    const { __stack_pointer: stack, __blood_rt_tls: thread, __blood_wasm_latch: latch } = this.#exports
    if (!host.suspends || !stack || !thread || !latch) lanes = 1
    this.#lanes = Array.from({ length: lanes }, () => ({ handle: 0n, fiber: null, version: -1, busy: 0, last: Promise.resolve() }))
    this.#lanes[0].handle = this.#handle
    this.#lanes[0].fiber = host.main
    if (lanes > 1) {
      host.stack = stack
      host.thread = thread.value
      host.latch = latch.value
      host.main.top = host.main.sp = stack.value
      this.#exports.web_number(this.#handle, 1, lanes)
      this.#note()
    }
    this.#exports.web_greet(lanes)
  }

  /** Answers a question of the window, which is JSON. */
  ask(json) {
    const ask = JSON.parse(json)
    const [kind] = Object.keys(ask)
    const it = ask[kind]
    const n = this.#lanes.length
    if (kind === 'Stop') return this.#stop(it.id)
    if (kind === 'Run') return this.#askLane(it.effect === 'Reads' ? this.#idlest() : 0, json, it)
    if (n === 1) return this.#askLane(0, json)
    // Results are where they were made.
    const home = (result) => (result - 1) % n
    const split = (all, of, name) => Promise.all([...new Set(all.map((x) => home(of(x))))].map((k) => this.#askLane(k, JSON.stringify({ [kind]: { [name]: all.filter((x) => home(of(x)) === k) } }))))
    if (kind === 'Rows') return split(it.spans, (s) => s.result, 'spans')
    if (kind === 'Forget') return split(it.results, (r) => r, 'results')
    return this.#askLane(it.result > 0 ? home(it.result) : 0, json)
  }

  // A lane with the least to do, and the session's own last, so that what changes the session needn't wait for a query. Without a model,
  // the session's state can only be where it is.
  #idlest() {
    let best = 0
    if (this.#model) for (let k = this.#lanes.length - 1; k > 0; k--) if (this.#lanes[k].busy <= this.#lanes[best].busy) best = k
    return best
  }

  // Lanes answer their questions one after another.
  #askLane(k, json, run) {
    const lane = this.#lanes[k]
    lane.busy++
    const last = k === 0 ? this.#last : lane.last
    // Queries that were asked for before a change don't see it.
    const changes = run && run.effect !== 'Reads'
    const asked = changes ? ++this.#changes : this.#changes
    const before = changes && this.#starting.size > 0 ? Promise.all([last, ...this.#starting]) : last
    let started = () => {}
    if (k > 0 && run) {
      const start = new Promise((resolve) => (started = () => (this.#starting.delete(start), resolve())))
      this.#starting.add(start)
    }
    const turn = before.then(async () => {
      let stopper = 0n
      let failed
      try {
        if (k > 0 && run && !this.#ready(lane, k)) {
          if (asked !== this.#changes) throw new Error('not enough memory for one more query at a time')
          return this.#askLane(0, json, run)
        }
        started()
        const at = this.#lanes[k]
        if (run && this.#host.suspends) {
          stopper = this.#exports.web_stopper(at.handle)
          this.#going.set(run.id, { stopper, fiber: at.fiber })
        }
        const going = Math.max(this.#going.size, 1)
        failed = await this.#lend(json, (p, n) => this.#call(at.fiber, () => this.#ask(at.handle, p, n, going)))
        if (!failed && k === 0 && run && run.effect !== 'Reads') this.#note()
      } catch (e) {
        throw this.#stopped(e)
      } finally {
        started()
        if (run) this.#going.delete(run.id)
        if (stopper) this.#exports.web_free_stopper(stopper)
        lane.busy--
      }
      if (failed) throw new Error('the session is closed')
    })
    const over = turn.catch(() => {})
    if (k === 0) this.#last = over
    else lane.last = over
    return turn
  }

  // Keeps the state that the session has now for the other lanes. It is idle.
  #note() {
    if (this.#lanes.length < 2) return
    if (this.#model) this.#exports.web_close_session(this.#model)
    this.#model = this.#exports.web_beside(this.#handle)
    this.#version++
  }

  // Brings an idle lane to that state. Most notebooks never need all lanes, so that each is made when it is first used.
  #ready(lane, k) {
    if (!this.#model) return false
    if (!lane.fiber) {
      const at = this.#exports.blood_alloc(STACK, 16) >>> 0
      if (!at) return false
      lane.fiber = new Fiber(at + STACK)
    }
    if (!lane.handle) {
      lane.handle = this.#exports.web_beside(this.#model)
      if (!lane.handle) return false
      this.#exports.web_number(lane.handle, k + 1, this.#lanes.length)
      lane.version = this.#version
    }
    if (lane.version !== this.#version) {
      if (!this.#exports.web_follow(this.#model, lane.handle)) return false
      lane.version = this.#version
    }
    return true
  }

  // A query that computes hears of it when it waits again, as the module has one thread.
  #stop(id) {
    const run = this.#going.get(id)
    if (!run?.stopper) return
    this.#exports.web_stop(run.stopper)
    run.fiber.wake()
  }

  // Calls an export that may wait.
  #call(fiber, body) {
    return this.#host.suspends ? this.#host.call(fiber, body) : body()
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
      failed = await this.#lend(sql, (at, n) => this.#lend(values, (from, size) => this.#call(this.#host.main, () => this.#run(this.#handle, at, n, from, size, most, paged))))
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
