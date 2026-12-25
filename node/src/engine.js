// One engine process, `iceblood pipe`, and the frames that go to it and come back. docs/pipe.md describes them.
import { spawn } from 'node:child_process'
import { bundled, MISSING } from './binary.js'
import { CLOSED, LOST, QueryError } from './errors.js'

const PROTOCOL = 1
const HEAD_BYTES = 8
const READ_AHEAD = 1 << 20
const KEPT_ERRORS = 1 << 16
const CLOSE_MS = 5000
const ILLEGAL_INSTRUCTION = 0xc000001d // Windows' exit code for it

/** Speaks the protocol, without knowing about results. Only `stop` and `close` may be called while another call is running. */
export class Engine {
  #process
  #program
  #chunks = []
  #waiting = 0 // bytes in #chunks
  #ended = false
  #wake = () => {}
  #errors = Buffer.alloc(0)
  #exited
  #closing
  #held = 0

  static async start(options, env) {
    const e = new Engine()
    e.#program = bundled()
    if (!e.#program) throw new QueryError({ message: MISSING, sqlstate: LOST })
    e.#spawn(options, env)
    const release = e.hold()
    try {
      const hello = await e.readJson()
      if (hello.error) throw new QueryError(hello.error)
      if (hello.protocol !== PROTOCOL) {
        throw new QueryError({ message: `${e.#program} is ${hello.version}, whose protocol ${hello.protocol} this package doesn't speak`, sqlstate: LOST })
      }
      e.version = hello.version
      return e
    } catch (error) {
      await e.close()
      throw error
    } finally {
      release()
    }
  }

  #spawn(options, env = process.env) {
    // In a group of its own, since Ctrl-C reaches every process of the terminal's. The program that uses the package decides what it means.
    const p = spawn(this.#program, ['pipe', ...options], { env, detached: true, windowsHide: true })
    this.#process = p
    this.#exited = new Promise((resolve) => {
      p.once('exit', (code, signal) => resolve({ code, signal }))
      p.once('error', (cause) => resolve({ cause }))
    })
    const end = () => {
      this.#ended = true
      this.#wake()
    }
    p.once('error', end)
    p.stdout.on('data', (chunk) => {
      this.#chunks.push(chunk)
      this.#waiting += chunk.length
      if (this.#waiting >= READ_AHEAD) p.stdout.pause()
      this.#wake()
    })
    p.stdout.on('error', end).once('close', end)
    // Writing to an engine that has ended. The next read says so.
    p.stdin.on('error', () => {})
    p.stderr.on('error', () => {}).on('data', (chunk) => {
      this.#errors = Buffer.concat([this.#errors, chunk]).subarray(-KEPT_ERRORS)
    })
    for (const x of [p, p.stdin, p.stdout, p.stderr]) x.unref?.()
  }

  /** Keeps Node from exiting until the returned function is called. An idle connection doesn't. */
  hold() {
    const { stdout } = this.#process
    if (this.#held++ === 0) stdout.ref?.()
    return () => {
      if (--this.#held === 0) stdout.unref?.()
    }
  }

  ask(id, sql, values) {
    this.#send(JSON.stringify({ id, sql, stop: 0 }), values)
  }

  /** Cancels request `id`, or does nothing if it is over. */
  stop(id) {
    if (this.usable) this.#send(JSON.stringify({ id: 0, sql: '', stop: id }), new Uint8Array())
  }

  #send(json, values) {
    const request = Buffer.from(json)
    const { stdin } = this.#process
    stdin.cork()
    for (const frame of [request, values]) {
      const head = Buffer.alloc(HEAD_BYTES)
      head.writeBigUInt64LE(BigInt(frame.length))
      stdin.write(head)
      if (frame.length) stdin.write(frame)
    }
    stdin.uncork()
  }

  async readJson() {
    return JSON.parse((await this.readFrame()).toString())
  }

  /** The next frame, or undefined if it is empty. It starts at a multiple of 8 bytes, so Arrow can use it as it is. */
  async readFrame() {
    const size = Number((await this.#read(HEAD_BYTES)).readBigUInt64LE())
    return size === 0 ? undefined : this.#read(size)
  }

  async #read(size) {
    const into = Buffer.allocUnsafeSlow(size)
    let at = 0
    while (at < size) {
      if (this.#chunks.length === 0) {
        await this.#more()
        continue
      }
      const chunk = this.#chunks[0]
      const n = chunk.copy(into, at)
      at += n
      this.#waiting -= n
      if (n === chunk.length) this.#chunks.shift()
      else this.#chunks[0] = chunk.subarray(n)
    }
    return into
  }

  async #more() {
    if (this.#closing) throw closed()
    if (this.#ended) throw await this.#died()
    await new Promise((resolve) => {
      this.#wake = resolve
      this.#process.stdout.resume()
    })
  }

  async #died() {
    const how = await this.#exit()
    await this.close()
    if (how.cause) return new QueryError({ message: `can't start ${this.#program}: ${how.cause.message}`, sqlstate: LOST }, { cause: how.cause })
    const illegal = how.signal === 'SIGILL' || how.code === ILLEGAL_INSTRUCTION
    const said = illegal && process.arch === 'x64' ? 'illegal instruction. The x86-64 engine needs a CPU with AVX2' : this.#said()
    return new QueryError({ message: `the engine ended with ${how.signal ?? `code ${how.code}`}${said && `: ${said}`}`, sqlstate: LOST })
  }

  /** What the engine last wrote to standard error, up to the usage that follows a wrong option. */
  #said() {
    return this.#errors.toString().replaceAll('\r', '').split('\nusage:')[0].trim().replace(/^iceblood: /, '')
  }

  /** How the process ended. One that doesn't end by itself is killed. */
  async #exit() {
    this.#process.ref()
    const timer = setTimeout(() => this.#process.kill('SIGKILL'), CLOSE_MS)
    const how = await this.#exited
    clearTimeout(timer)
    return how
  }

  get usable() {
    return !this.#closing
  }

  /** Ends the engine, which rolls back an open transaction and removes its temporary files. */
  close() {
    this.#closing ??= (async () => {
      this.#process.stdin?.destroy()
      this.#process.stdout?.destroy()
      this.#chunks = []
      this.#wake()
      await this.#exit()
      this.#process.stderr?.destroy()
    })()
    return this.#closing
  }
}

export const closed = () => new QueryError({ message: 'the connection is closed', sqlstate: CLOSED })
