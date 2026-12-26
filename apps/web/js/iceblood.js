// iceblood for web pages: a session in a worker of its own. session.js has the one that runs in the thread that loads it.
import { CLOSED, QueryError } from './errors.js'

export { CLOSED, LOST, QueryError } from './errors.js'

function startWorker() {
  const here = import.meta.url
  if (here.startsWith('http') && new URL(here).origin !== location.origin) {
    // A page can't start a worker of another server, such as a CDN, but one of its own that imports it.
    const code = `import ${JSON.stringify(here.replace(/[^/]*$/, 'worker.js'))}`
    return new Worker(URL.createObjectURL(new Blob([code], { type: 'text/javascript' })), { type: 'module' })
  }
  // Bundlers look for exactly this expression.
  return new Worker(new URL('./worker.js', import.meta.url), { type: 'module' })
}

/** A session in a worker, with the methods of `Session`. */
export class Client {
  #worker = startWorker()
  #waiting = new Map()
  #asked = 0
  #closed = false

  /** Takes the options of `Session.open`, and as `module` a compiled module or its URL. */
  static async open({ module = new URL('./iceblood.wasm', import.meta.url).href, ...options } = {}) {
    const c = new Client()
    c.#worker.onmessage = ({ data: { id, answer, error } }) => {
      const { resolve, reject } = c.#waiting.get(id)
      c.#waiting.delete(id)
      if (!error) resolve(answer)
      else reject(error.name === 'QueryError' ? new QueryError(error) : new Error(error.message))
    }
    c.#worker.onerror = (e) => c.#fail(new Error(e.message ?? "can't load worker.js, which has to be served beside iceblood.js"))
    await c.#ask('open', { module, ...options }).catch((e) => {
      c.close()
      throw e
    })
    return c
  }

  query(sql, values, paged = false) {
    return this.#ask('query', [sql, values, paged])
  }

  read(cursor, cancel) {
    return this.#ask('read', [cursor, cancel])
  }

  show(sql, limit) {
    return this.#ask('show', [sql, limit])
  }

  addFile(name, data) {
    return this.#ask('addFile', [name, data])
  }

  removeFile(name) {
    return this.#ask('removeFile', name)
  }

  /** Ends the worker, and with it a query that is running. */
  close() {
    this.#worker.terminate()
    this.#closed = true
    this.#fail(new QueryError({ message: 'the session was closed', sqlstate: CLOSED }))
  }

  #ask(op, arg) {
    return new Promise((resolve, reject) => {
      if (this.#closed) throw new QueryError({ message: 'the session is closed', sqlstate: CLOSED })
      this.#waiting.set(++this.#asked, { resolve, reject })
      this.#worker.postMessage({ id: this.#asked, op, arg })
    })
  }

  #fail(why) {
    for (const { reject } of this.#waiting.values()) reject(why)
    this.#waiting.clear()
  }
}
