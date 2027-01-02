// The notebook's page: draws what the window presents on a canvas, passes it events, and carries messages between it and the
// engine in engine.js.
import { Canvas, checkLayout } from './canvas.js'
import { controls, editing } from './access.js'
import { FILES } from './host.js'

const canvas = document.querySelector('canvas')
const editor = document.querySelector('#editor')
const access = document.querySelector('#access')
const encoder = new TextEncoder()
const decoder = new TextDecoder()
// Inside a post: the results alone, and the page around the frame keeps the keyboard and what the notebook doesn't scroll.
const player = new URLSearchParams(location.search).has('player')
const mac = /Mac|iPhone|iPad/.test(navigator.platform)
let api = null
let page = 0n
let zoom = 1

const load = async (path, as) => {
  const r = await fetch(new URL(path, import.meta.url))
  if (!r.ok) throw new Error(`${path}: ${r.status} ${r.statusText}`)
  return r[as]()
}
const now = () => BigInt(Math.round(performance.now() * 1e6))
const bytesAt = (at, n) => new Uint8Array(api.memory.buffer, at >>> 0, n >>> 0)

// Calls `body` with a copy of `bytes` in the module's memory.
function lend(bytes, body) {
  const at = api.blood_alloc(bytes.length + 1, 16) >>> 0
  bytesAt(at, bytes.length).set(bytes)
  const r = body(at, bytes.length)
  api.blood_free(at, bytes.length + 1)
  return r
}

// How long a query that is to stop may take for it, in ms. The engine hears of it only when it waits for the network.
const PATIENCE = 500

// The engine. One that doesn't stop a query soon, or that stopped by itself, is replaced by a new one.
const engine = {
  setup: [],
  files: [],
  worker: null,
  module: undefined,
  waiting: [],
  ready: false,
  tried: 0,
  since: new Map(), // by the number of a run, when it began
  stopping: new Map(), // and who ends the engine if it doesn't stop

  start() {
    this.ready = false
    const w = (this.worker = new Worker(new URL('./engine.js', import.meta.url), { type: 'module' }))
    w.onmessage = ({ data }) => {
      if (w !== this.worker) return
      if (data.module) this.module = data.module
      else if (data.over) this.over(data.over)
      else if (data.said) {
        if (!this.ready) for (const file of this.files.slice(this.sent)) w.postMessage({ op: 'add', file })
        this.ready = true
        for (const ask of this.waiting.splice(0)) w.postMessage({ op: 'ask', ...ask })
        lend(data.said, (at, n) => api.notebook_hear(page, at, n, now()))
        if (!data.said.length) return
        this.tried = 0
        draw.soon()
      } else if (data.opening) this.wrong(data.failed)
      else this.replace()
    }
    w.onerror = (e) => this.wrong(e.message ?? 'the worker could not start')
    this.sent = this.files.length
    w.postMessage({ op: 'open', module: this.module, setup: this.setup, files: this.files })
  },

  stop(id) {
    if (!this.since.has(id) || this.stopping.has(id)) return
    this.stopping.set(id, setTimeout(() => this.end(), PATIENCE))
    if (!this.ready) return this.end()
    this.worker.postMessage({ op: 'ask', json: JSON.stringify({ Stop: { id } }) })
  },

  over(id) {
    clearTimeout(this.stopping.get(id))
    this.stopping.delete(id)
    this.since.delete(id)
  },

  // Answers for the engine, which computes and hears nothing. What else it ran starts again with the next one.
  end() {
    for (const id of this.stopping.keys()) {
      const said = encoder.encode(JSON.stringify({ Failed: { id, line: 0, column: 0, what: 'interrupted', us: Math.round((performance.now() - this.since.get(id)) * 1000) } }))
      const message = new Uint8Array([...encoder.encode(`${said.length} 0\n`), ...said])
      lend(message, (at, n) => api.notebook_hear(page, at, n, now()))
    }
    this.replace(true)
  },

  replace(again = false) {
    this.worker.terminate()
    this.waiting = []
    for (const id of [...this.since.keys()]) this.over(id)
    api.notebook_died(page, again)
    if (++this.tried > 3) return this.wrong('it stops again and again')
    this.start()
    draw.soon()
  },

  wrong(what) {
    console.error(what)
    lend(encoder.encode(`The engine can't start: ${what}`), (at, n) => api.notebook_wrong(page, at, n))
    draw.soon()
  },

  // Makes a file readable for the engine, and returns the URL that it reads it at.
  add(blob) {
    let name = blob.name
    for (let i = 2; this.files.some(([n]) => n === name); i++) name = blob.name.replace(/(\.|$)/, `_${i}$1`)
    this.files.push([name, blob])
    if (this.ready) this.worker.postMessage({ op: 'add', file: [name, blob] })
    return FILES + encodeURIComponent(name)
  },

  ask(json) {
    // The window may ask in the middle of a call into it, which has to be over before it hears more.
    const run = json.startsWith('{"Run"') ? JSON.parse(json).Run.id : 0
    if (run) this.since.set(run, performance.now())
    if (json.startsWith('{"Stop"')) queueMicrotask(() => this.stop(JSON.parse(json).Stop.id))
    else if (this.ready) this.worker.postMessage({ op: 'ask', json, run })
    else this.waiting.push({ json, run })
  },
}

const surface = new Canvas(canvas, () => api.memory.buffer)

const draw = {
  queued: false,
  timer: 0,
  times: [],
  soon() {
    if (this.queued) return
    this.queued = true
    requestAnimationFrame(() => this.now())
  },
  now() {
    this.queued = false
    clearTimeout(this.timer)
    const from = performance.now()
    const wall = Date.now() / 1000 - new Date().getTimezoneOffset() * 60
    const next = api.notebook_frame(page, now(), wall)
    this.times.push(performance.now() - from)
    if (this.times.length > 1000) this.times.shift()
    if (document.body.style.background !== surface.ground) document.body.style.background = surface.ground
    const z = api.notebook_zoom(page) / 1000
    if (z !== zoom) fit(z)
    if (next & 1) this.soon()
    else if (next & 2) this.timer = setTimeout(() => this.soon(), 100)
  },
}

function fit(z = zoom) {
  zoom = z
  surface.fit(zoom)
  access.style.transform = `scale(${zoom})`
  const [w, h] = [surface.width, surface.height]
  send(2, 0, w * 16, h * 16)
  api.notebook_resize(page, w, h)
  draw.soon()
}

function send(kind, mods, a, b) {
  api.notebook_event(page, kind, mods, Math.round(a), Math.round(b), now())
  draw.soon()
}

// Either of Ctrl and Cmd is the main key.
const mods = (e) => (e.metaKey || e.ctrlKey ? 1 : 0) | (e.shiftKey ? 2 : 0) | (e.altKey ? 4 : 0)
const at = (e) => {
  const r = canvas.getBoundingClientRect()
  return [((e.clientX - r.left) * 16) / zoom, ((e.clientY - r.top) * 16) / zoom]
}
const button = (e) => ({ 0: 0, 1: 2, 2: 1 })[mac && e.ctrlKey && e.button === 0 ? 2 : e.button] << 16
const KEYS = { Tab: 9, Enter: 13, Escape: 27, Backspace: 127, ArrowUp: 0xf700, ArrowDown: 0xf701, ArrowLeft: 0xf702, ArrowRight: 0xf703, Delete: 0xf728, Home: 0xf729, End: 0xf72b, PageUp: 0xf72c, PageDown: 0xf72d }

function insert(text) {
  if (text) lend(encoder.encode(text), (p, n) => api.notebook_paste(page, p, n))
  draw.soon()
}

function listen() {
  // A finger that moves scrolls what is under it, and goes on for a while when it lifts. One that doesn't is a click.
  let finger = null
  const wheel = (x, y) => send(6, 1 << 22, (x * 16) / zoom, (y * 16) / zoom)
  const glide = (f) => {
    if (f !== finger || Math.hypot(f.vx, f.vy) < 0.02) return
    wheel(f.vx * 16, f.vy * 16)
    f.vx *= 0.95
    f.vy *= 0.95
    requestAnimationFrame(() => glide(f))
  }
  canvas.onpointermove = (e) => {
    if (e.pointerType !== 'touch') return send(3, mods(e), ...at(e))
    const f = finger
    if (!f || f.id !== e.pointerId) return
    const [dx, dy] = [e.clientX - f.x, e.clientY - f.y]
    if (!f.moved && Math.hypot(dx, dy) < 8) return
    // A move that is mostly along one axis stays on it.
    if (!f.moved) f.across = Math.abs(dx) > Math.abs(dy)
    f.moved = true
    const [x, y] = f.across ? [dx, 0] : [0, dy]
    const ms = Math.max(1, e.timeStamp - f.t)
    f.vx = 0.6 * f.vx + (0.4 * x) / ms
    f.vy = 0.6 * f.vy + (0.4 * y) / ms
    Object.assign(f, { x: e.clientX, y: e.clientY, t: e.timeStamp })
    wheel(x, y)
  }
  canvas.onpointercancel = () => (finger = null)
  canvas.onpointerdown = (e) => {
    canvas.focus()
    if (e.pointerType === 'touch') {
      finger = { id: e.pointerId, x: e.clientX, y: e.clientY, t: e.timeStamp, vx: 0, vy: 0, moved: false }
      canvas.setPointerCapture(e.pointerId)
      return send(3, 0, ...at(e))
    }
    canvas.setPointerCapture(e.pointerId)
    send(4, mods(e) | button(e), ...at(e))
  }
  canvas.onpointerup = (e) => {
    if (e.pointerType !== 'touch') return send(5, mods(e) | button(e), ...at(e))
    const f = finger
    if (!f || f.id !== e.pointerId) return
    if (f.moved) return e.timeStamp - f.t < 60 ? glide(f) : undefined
    send(4, 0, ...at(e))
    send(5, 0, ...at(e))
  }
  canvas.oncontextmenu = (e) => e.preventDefault()
  canvas.addEventListener(
    'wheel',
    (e) => {
      if (player && Math.abs(e.deltaY) >= Math.abs(e.deltaX) && api.notebook_at_end(page, e.deltaY > 0)) return
      e.preventDefault()
      const each = (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? innerHeight : 1) * (16 / zoom)
      send(6, mods(e) | (1 << 22), -e.deltaX * each, -e.deltaY * each)
    },
    { passive: false },
  )
  canvas.onkeydown = editor.onkeydown = (e) => {
    if (e.isComposing || e.keyCode === 229 || (e.key === 'Tab' && e.target === canvas)) return
    const m = mods(e) | (e.repeat ? 16 : 0)
    if (KEYS[e.key]) {
      e.preventDefault()
      return send(7, m, KEYS[e.key], 0)
    }
    if ([...e.key].length !== 1) return
    if (m & 1) {
      // The browser keeps those of its own that the window has no use for, and says itself what is pasted.
      if (!'skf.o=+-0cxazy/'.includes(e.key.toLowerCase())) return
      e.preventDefault()
      return send(7, m, e.key.toLowerCase().codePointAt(0), 0)
    }
    e.preventDefault()
    send(8, m & ~4, 0, e.key.codePointAt(0))
  }
  addEventListener('paste', (e) => {
    e.preventDefault()
    insert(e.clipboardData.getData('text/plain'))
  })
  addEventListener('resize', () => fit())
  addEventListener('dragover', (e) => e.preventDefault())
  addEventListener('drop', (e) => {
    e.preventDefault()
    show(e.dataTransfer.files)
  })
  // Back, forward, and another link in the same tab.
  addEventListener('popstate', () => turn())
}

function show(files) {
  for (const file of files) lend(encoder.encode(engine.add(file)), (p, n) => api.notebook_dropped(page, p, n))
  draw.soon()
}

const chooser = Object.assign(document.createElement('input'), { type: 'file', multiple: true, accept: '.parquet,.csv,.tsv,.txt,.json,.jsonl,.ndjson,.gz,.zst' })
chooser.onchange = () => {
  show(chooser.files)
  chooser.value = ''
}

// The notebook in the page's address: `#sql=`, which servers don't see, or `?sql=`.
const linked = () => new URLSearchParams(location.hash.slice(1)).get('sql') ?? new URLSearchParams(location.search).get('sql')
const linkTo = (text) => `${location.origin}${location.pathname}#sql=${encodeURIComponent(text)}`

// What sample.json and notebooks.json say. The first notebook is at the address of the demo itself, each other one at its own below that.
let sample = {}
let notebooks = []
const base = new URL('./', import.meta.url)
const texts = new Map()
const textOf = (path) => {
  if (!texts.has(path)) texts.set(path, load(path, 'text').catch((e) => (texts.delete(path), Promise.reject(e))))
  return texts.get(path)
}

// The notebook that the address asks for: what notebooks.json says of its page, its name, its text, and whether its cells wait until they are told to run.
async function asked() {
  const slug = location.pathname.slice(base.pathname.length).split('/')[0]
  const own = notebooks.find((n) => n.slug && n.slug === slug)
  const about = own ?? notebooks.find((n) => !n.slug)
  const given = linked()
  if (given !== null) return { about, name: 'query.sql', text: given, wait: false }
  const name = own?.file ?? sample.notebook
  // What reads hundreds of MB isn't downloaded unasked. `?run` asks.
  const wait = (sample.waits ?? []).includes(name) && !new URLSearchParams(location.search).has('run')
  return { about, name, text: await textOf(own ? `./${slug}/notebook.sql` : name), wait }
}

// Shows the notebook of the address in the window that is open. The last one asked for wins.
let turns = 0
async function turn() {
  const mine = ++turns
  const { about, name, text, wait } = await asked()
  if (mine !== turns) return
  lend(encoder.encode(name), (a, n) => lend(encoder.encode(text), (b, m) => api.notebook_show(page, a, n, b, m)))
  if (wait) api.notebook_wait(page)
  if (about) {
    document.title = about.page
    document.querySelector('meta[name=description]')?.setAttribute('content', about.description)
    document.querySelector('link[rel=canonical]')?.setAttribute('href', new URL(about.slug ? `./${about.slug}/` : './', base))
  }
  draw.soon()
}

function visit({ slug }) {
  history.pushState(null, '', new URL(slug ? `./${slug}/` : './', base))
  turn().catch(() => location.reload())
}

// A frame of another site may not use the clipboard by itself, but may copy a selection.
function copySelected(text) {
  const from = document.activeElement
  const field = Object.assign(document.createElement('textarea'), { value: text, style: 'position: fixed; opacity: 0' })
  document.body.append(field)
  field.select()
  document.execCommand('copy')
  field.remove()
  from?.focus()
}
const copy = (text) => (navigator.clipboard?.writeText(text) ?? Promise.reject()).catch(() => copySelected(text))

async function open() {
  // The text has to be measured with the fonts that it is drawn in.
  await document.fonts.ready
  const [told, list, module] = await Promise.all([load('./sample.json', 'json'), load('./notebooks.json', 'json').catch(() => []), WebAssembly.compileStreaming(fetch(new URL('./window.wasm', import.meta.url)))])
  sample = told
  notebooks = list
  const first = asked()
  const env = {
    ...surface.imports(controls(access, () => api.memory.buffer, send)),
    notebook_editor: editing(canvas, editor, bytesAt, insert, send),
    notebook_ask: (p, n) => engine.ask(decoder.decode(bytesAt(p, n))),
    notebook_copy: (p, n) => copy(decoder.decode(bytesAt(p, n))),
    notebook_link: (p, n) => copy(linkTo(decoder.decode(bytesAt(p, n)))),
    notebook_keep: (p, n) => engine.setup.push(decoder.decode(bytesAt(p, n))),
    notebook_pick: () => chooser.click(),
    notebook_visit: (p, n) => visit(notebooks.find((x) => x.file === decoder.decode(bytesAt(p, n)))),
  }
  api = (await WebAssembly.instantiate(module, { env })).exports
  api.__wasm_call_ctors?.()
  checkLayout(api)
  surface.fit(1)
  const notebook = await first
  const dark = matchMedia('(prefers-color-scheme: dark)')
  const [name, body] = [encoder.encode(notebook.name), encoder.encode(notebook.text)]
  const names = encoder.encode(notebooks.map((n) => n.file).join('\n'))
  page = lend(name, (a, n) => lend(body, (b, m) => lend(names, (c, l) => api.notebook_open(surface.width, surface.height, dark.matches, a, n, b, m, c, l))))
  if (notebook.wait) api.notebook_wait(page)
  if (player) api.notebook_player(page)
  dark.addEventListener('change', () => { api.notebook_scheme(page, dark.matches); draw.soon() })
  listen()
  send(13, 0, 0, 0)
  draw.now()
  document.body.classList.add('open')
  if (!player) canvas.focus()
  engine.setup = sample.setup
  engine.start()
}

document.documentElement.classList.toggle('player', player)
open().catch((e) => {
  console.error(e)
  document.querySelector('#loading').textContent = `The notebook can't open here: ${e.message}`
})

window.notebook = { draw, engine }
