// The functions that the module imports: connections that `fetch` answers, a clock, and where answers go.
//
// The module writes HTTP/1.1 requests in absolute form, as to a forward proxy, and reads HTTP/1.1 responses. With JSPI the
// module is suspended while it waits, and requests run side by side. Without it they run one after another over synchronous
// XMLHttpRequest, which browsers allow in workers.
//
// A suspended module may be called again. Each call that can be suspended is made by a `Fiber`, which has a stack of its own in the
// module's memory, and `Host` lets one of them go on at a time.

const decoder = new TextDecoder('latin1')
const encoder = new TextEncoder()

/** Whether the browser can suspend a module that waits. */
export const canSuspend = typeof WebAssembly.Suspending === 'function' && typeof WebAssembly.promising === 'function'

// `fetch` sets or refuses these. Leaving out User-Agent avoids a preflight request.
const OWN = new Set(['host', 'user-agent', 'accept-encoding', 'content-length', 'connection'])

/** The origin of files that were registered with `Host.addFile`. */
export const FILES = 'http://files.localhost/'

// Google serves an object at two addresses. The usual one answers pages only if the bucket has CORS rules, which few public
// buckets do; the JSON API's answers every page, with the same bytes, ranges, statuses and an ETag of its own.
const GOOGLE = /^(https:\/\/storage\.googleapis\.com)\/(?!(?:storage|download|upload)\/)([^/?]+)\/([^?]+)(?:\?.*)?$/

function googleApi(url) {
  const [, server, bucket, key] = GOOGLE.exec(url)
  return `${server}/storage/v1/b/${bucket}/o/${encodeURIComponent(decodeURIComponent(key))}?alt=media`
}

// Where in Blood's thread block (std.rt.RtTls) it says what a call is in the middle of: the address of the innermost scope's cancellation
// flag and of its hub, and how deep the call is in code that can't be interrupted.
const KEPT = [72, 80, 280]
const NOTHING_KEPT = KEPT.map(() => 0n)

// Blood's latch (ensure_wasm_latch_runtime in its compiler) has a bit for running code and counts the imports that are being called, as
// if they all ended in the order of a stack. So each fiber has its own. After a trap it says for good that the module can't be called.
const DEAD = 2

/** The part of the module's memory that a call keeps its variables in, which grows down from `top`. */
export class Fiber {
  constructor(top = 0) {
    this.top = top
    this.sp = top
    this.kept = NOTHING_KEPT
    this.latch = 0
    this.news = false // whether a connection has had something since the last wait
    this.resume = null // ends its wait
  }

  wake() {
    this.news = true
    this.resume?.()
  }
}

class Connection {
  constructor(host) {
    this.host = host
    this.fiber = host.running // who waits for it
    this.parts = [] // what was sent of a request
    this.closed = false
    this.asked = null // a request that a synchronous host has yet to make
    this.start()
  }

  start() {
    this.queue = [] // chunks of the response
    this.at = 0 // how far the first one was read
    this.failed = false
    this.abort = null
  }

  send(bytes) {
    this.parts.push(bytes)
    const all = this.parts.length === 1 ? bytes : join(this.parts)
    this.parts = [all]
    const end = headEnd(all)
    if (end < 0) return
    const lines = decoder.decode(all.subarray(0, end)).split('\r\n')
    const [method, url] = lines[0].split(' ')
    const headers = {}
    let length = 0
    for (const line of lines.slice(1)) {
      const colon = line.indexOf(':')
      const name = line.slice(0, colon).toLowerCase()
      const value = line.slice(colon + 1).trim()
      if (name === 'content-length') length = Number(value)
      if (!OWN.has(name)) headers[name] = value
    }
    if (all.length < end + 4 + length) return
    const body = length > 0 ? all.slice(end + 4, end + 4 + length) : undefined
    this.parts = []
    this.start()
    const request = { method, url, headers, body }
    if (!this.host.suspends) this.asked = request
    else if (url.startsWith(FILES)) this.run(() => this.readFile(request, (blob) => blob.arrayBuffer()))
    else this.run((signal) => this.fetch(request, signal))
  }

  async run(work) {
    const abort = new AbortController()
    this.abort = abort
    try {
      await work(abort.signal)
    } catch {
      if (!abort.signal.aborted) this.failed = true
    }
    if (!abort.signal.aborted) this.fiber?.wake()
  }

  push(chunk) {
    if (chunk.length === 0 || this.closed) return
    this.queue.push(chunk)
    this.fiber?.wake()
  }

  async fetch({ method, url, headers, body }, signal) {
    const get = (at) => fetch(at, { method, headers, body, signal, credentials: 'omit', cache: 'no-store' })
    const bucket = this.closedBucket(method, url)
    let response
    if (bucket && this.host.closed.has(bucket)) response = await get(googleApi(url))
    else {
      try {
        response = await get(url)
      } catch (e) {
        if (!bucket || signal.aborted) throw e
        response = await get(googleApi(url))
        this.host.closed.add(bucket)
      }
    }
    const known = Object.fromEntries(response.headers)
    if (!this.pushHead(response.status, known, headers.range, method)) {
      const all = new Uint8Array(await response.arrayBuffer())
      return this.pushWhole(response.status, known, headers.range, all)
    }
    if (method === 'HEAD' || !response.body) return
    const reader = response.body.getReader()
    for (;;) {
      const { done, value } = await reader.read()
      if (done || signal.aborted) return
      this.push(value)
    }
  }

  // The Google bucket of an object that is read, which may have no CORS rules.
  closedBucket(method, url) {
    return (method === 'GET' || method === 'HEAD') && GOOGLE.exec(url)?.[2]
  }

  // Makes the request while the module waits on the stack.
  ask() {
    const { method, url, headers, body } = this.asked
    this.asked = null
    if (url.startsWith(FILES)) {
      try {
        this.readFile({ method, url, headers }, (blob) => new FileReaderSync().readAsArrayBuffer(blob))
      } catch {
        this.failed = true
      }
      return
    }
    const get = (at) => {
      const x = new XMLHttpRequest()
      x.open(method, at, false)
      x.responseType = 'arraybuffer'
      for (const name in headers) x.setRequestHeader(name, headers[name])
      x.send(body)
      if (x.status === 0) throw new Error('refused') // which Firefox doesn't throw by itself
      return x
    }
    const bucket = this.closedBucket(method, url)
    const closed = bucket && this.host.closed.has(bucket)
    let x
    try {
      x = get(closed ? googleApi(url) : url)
    } catch {
      try {
        if (!bucket || closed) throw new Error('no answer')
        x = get(googleApi(url))
        this.host.closed.add(bucket)
      } catch {
        this.failed = true
        return
      }
    }
    const known = {}
    for (const line of x.getAllResponseHeaders().split('\r\n')) {
      const colon = line.indexOf(':')
      if (colon > 0) known[line.slice(0, colon).toLowerCase()] = line.slice(colon + 1).trim()
    }
    const all = new Uint8Array(x.response ?? new ArrayBuffer(0))
    if (method === 'HEAD') this.pushHead(x.status, known, headers.range, method)
    else this.pushWhole(x.status, known, headers.range, all)
  }

  // A response whose length the browser doesn't tell, or tells of the encoded body, is sent once it is all here.
  pushHead(status, known, range, method) {
    if (method !== 'HEAD' && (known['content-encoding'] || !known['content-length'])) return false
    this.push(head(status, known, range, Number(known['content-length'] ?? 0)))
    return true
  }

  pushWhole(status, known, range, all) {
    this.push(head(status, known, range, all.length))
    this.push(all)
  }

  // Answers from a file of the page. `read` gives the bytes of a Blob.
  readFile({ method, url, headers }, read) {
    const file = this.host.files.get(decodeURIComponent(url.slice(FILES.length).split('?')[0]))
    if (!file) return this.pushWhole(404, {}, undefined, new Uint8Array(0))
    const [from, to] = span(headers.range, file.size)
    const known = { 'accept-ranges': 'bytes', etag: file.tag }
    const status = headers.range ? 206 : 200
    if (headers.range) known['content-range'] = `bytes ${from}-${to - 1}/${file.size}`
    if (method === 'HEAD') return this.push(head(status, known, headers.range, to - from))
    const give = (bytes) => this.pushWhole(status, known, headers.range, new Uint8Array(bytes))
    if (file.bytes) return this.pushWhole(status, known, headers.range, file.bytes.subarray(from, to))
    const bytes = read(file.blob.slice(from, to))
    return bytes instanceof Promise ? bytes.then(give) : give(bytes)
  }

  recv(into) {
    let n = 0
    while (n < into.length && this.queue.length > 0) {
      const chunk = this.queue[0]
      const take = Math.min(into.length - n, chunk.length - this.at)
      into.set(take === chunk.length ? chunk : chunk.subarray(this.at, this.at + take), n)
      n += take
      this.at += take
      if (this.at === chunk.length) {
        this.queue.shift()
        this.at = 0
      }
    }
    return n > 0 ? n : this.failed ? -2 : -1
  }

  close() {
    this.abort?.abort()
    this.asked = null
    this.closed = true
    this.queue = []
  }
}

function join(parts) {
  const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0))
  let at = 0
  for (const p of parts) {
    all.set(p, at)
    at += p.length
  }
  return all
}

function headEnd(b) {
  for (let i = 0; i + 3 < b.length; i++) if (b[i] === 13 && b[i + 1] === 10 && b[i + 2] === 13 && b[i + 3] === 10) return i
  return -1
}

function span(range, size) {
  if (!range) return [0, size]
  const [, a, b] = /^bytes=(\d*)-(\d*)$/.exec(range)
  if (a === '') return [Math.max(0, size - Number(b)), size]
  return [Math.min(Number(a), size), b === '' ? size : Math.min(Number(b) + 1, size)]
}

const DROPPED = new Set(['content-length', 'content-encoding', 'transfer-encoding', 'connection'])

function head(status, known, range, length) {
  let text = `HTTP/1.1 ${status} \r\ncontent-length: ${length}\r\n`
  for (const name in known) if (!DROPPED.has(name)) text += `${name}: ${known[name]}\r\n`
  // CORS hides Content-Range unless the store exposes it.
  if (status === 206 && !known['content-range'] && /^bytes=\d+-/.test(range ?? '')) {
    const from = Number(range.slice(6, range.indexOf('-')))
    text += `content-range: bytes ${from}-${from + length - 1}/*\r\n`
  }
  return encoder.encode(text + '\r\n')
}

export class Host {
  /** `suspends` is whether the module's waits are wrapped with JSPI. */
  constructor(suspends = canSuspend) {
    this.suspends = suspends
    this.connections = []
    this.files = new Map()
    this.closed = new Set() // Google's buckets without CORS rules
    this.running = null // the fiber that has the module, or is about to
    this.turns = [] // what those do that could go on
    this.stack = null // the module's stack pointer, if calls go beside each other
    this.thread = 0 // where its thread block is
    this.latch = 0 // where its latch is
    this.main = new Fiber() // the one with the module's own stack
    this.answer = { rows: [], error: null, stats: null }
    this.memory = null
    this.tags = 0
    this.seed = 0n
  }

  addFile(name, data) {
    const tag = `"${++this.tags}"`
    const bytes = data instanceof ArrayBuffer ? new Uint8Array(data) : ArrayBuffer.isView(data) ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength) : null
    this.files.set(name, { tag, bytes, blob: bytes ? null : data, size: bytes ? bytes.length : data.size })
    return FILES + encodeURIComponent(name)
  }

  /** Calls an export that may wait, on the stack of `fiber`, which has nothing else to do. */
  call(fiber, body) {
    return new Promise((resolve, reject) => {
      const over = (settle) => (x) => {
        if (this.running === fiber) {
          this.over()
          this.leave()
        }
        settle(x)
      }
      this.take(fiber, () => {
        try {
          Promise.resolve(body()).then(over(resolve), over(reject))
        } catch (e) {
          over(reject)(e)
        }
      })
    })
  }

  // Has `fiber` do `what` as soon as no other one has the module.
  take(fiber, what) {
    this.turns.push([fiber, what])
    this.next()
  }

  next() {
    if (this.running || this.turns.length === 0) return
    const [fiber, what] = this.turns.shift()
    this.running = fiber
    this.over()
    this.place(fiber)
    what()
  }

  // What the page calls while all are away has its stack below the one that the module's own has got to.
  leave() {
    this.running = null
    this.place({ sp: this.main.sp, kept: NOTHING_KEPT, latch: 0 })
    queueMicrotask(() => this.next())
  }

  place({ sp, kept, latch }) {
    if (!this.stack) return
    this.stack.value = sp
    const words = new DataView(this.memory.buffer)
    KEPT.forEach((at, i) => words.setBigUint64(this.thread + at, kept[i], true))
    if (words.getInt32(this.latch, true) !== DEAD) words.setInt32(this.latch, latch, true)
  }

  // No call is under way now, unless one ended with a trap.
  over() {
    if (!this.stack) return
    const words = new DataView(this.memory.buffer)
    if (words.getInt32(this.latch, true) !== 0) words.setInt32(this.latch, DEAD, true)
  }

  wait(ms) {
    const fiber = this.running
    if (this.stack) {
      const words = new DataView(this.memory.buffer)
      fiber.sp = this.stack.value
      fiber.kept = KEPT.map((at) => words.getBigUint64(this.thread + at, true))
      fiber.latch = words.getInt32(this.latch, true)
    }
    return new Promise((resolve) => {
      const done = () => {
        if (fiber.resume !== done) return // both ways to end a wait can come at once
        clearTimeout(timer)
        fiber.resume = null
        fiber.news = false
        this.take(fiber, () => {
          fiber.sp = fiber.top
          fiber.kept = NOTHING_KEPT
          fiber.latch = 0
          resolve()
        })
      }
      const timer = fiber.news ? 0 : setTimeout(done, ms)
      fiber.resume = done
      this.leave()
      if (fiber.news) queueMicrotask(done) // the module is still on JavaScript's stack
    })
  }

  // The first connection with a request makes it now. With nothing to ask there is nothing to wait for but the time.
  waitHere(ms) {
    const next = this.connections.find((c) => c?.asked)
    if (next) return next.ask()
    if (!(ms > 0)) return
    // A synchronous worker cannot run a timer while the module is on the stack. Isolated pages
    // allow this worker to park instead of polling the clock during retry backoff.
    if (typeof SharedArrayBuffer === 'function' && typeof WorkerGlobalScope !== 'undefined' && self instanceof WorkerGlobalScope) {
      this.timerWord ??= new Int32Array(new SharedArrayBuffer(4))
      Atomics.wait(this.timerWord, 0, 0, ms)
      return
    }
    const end = performance.now() + ms
    while (performance.now() < end);
  }

  view(at, n) {
    return new Uint8Array(this.memory.buffer, at >>> 0, n >>> 0)
  }

  imports() {
    const of = (fd) => this.connections[fd]
    const wait = this.suspends ? new WebAssembly.Suspending((ms) => this.wait(ms)) : (ms) => this.waitHere(ms)
    return {
      web_open: () => {
        let fd = this.connections.findIndex((c) => !c)
        if (fd < 0) fd = this.connections.length
        this.connections[fd] = new Connection(this)
        return fd
      },
      web_send: (fd, at, n) => of(fd).send(this.view(at, n).slice()),
      web_recv: (fd, at, n) => of(fd).recv(this.view(at, n)),
      web_ready: (fd) => (of(fd).queue.length > 0 || of(fd).failed ? 1 : 0),
      web_close: (fd) => {
        of(fd).close()
        this.connections[fd] = null
      },
      web_wait: wait,
      web_next_seed: () => ++this.seed,
      web_now: () => performance.now(),
      web_wall: () => performance.timeOrigin + performance.now(),
      web_random: (at, n) => {
        const bytes = new Uint8Array(n >>> 0)
        for (let i = 0; i < bytes.length; i += 65536) crypto.getRandomValues(bytes.subarray(i, i + 65536))
        this.view(at, n).set(bytes)
      },
      web_put: (what, at, n) => {
        const bytes = this.view(at, n).slice()
        if (what === 0) this.answer.rows.push(bytes)
        else if (what === 4) this.say?.(bytes)
        else this.answer[{ 1: 'error', 2: 'stats', 3: 'text' }[what]] = JSON.parse(new TextDecoder().decode(bytes))
      },
    }
  }
}
