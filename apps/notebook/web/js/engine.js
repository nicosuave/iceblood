// The engine behind the notebook's page: one session, which answers the window's questions in the order they came.
import { FILES } from './host.js'
import { Session } from './session.js'

let session

// Answers for an Iceberg REST catalog, whose tables are in catalog.json: `{ schema: { table: response of loadTable } }`. Public buckets
// have tables but seldom a catalog that answers without an account.
async function attach() {
  const r = await fetch(new URL('./catalog.json', import.meta.url))
  if (!r.ok) return
  const schemas = await r.json()
  const put = (path, body) => session.addFile(`google/v1/${path}`, new TextEncoder().encode(JSON.stringify(body)))
  put('config', { defaults: {}, overrides: {} })
  put('namespaces', { namespaces: Object.keys(schemas).map((s) => [s]) })
  // The engine looks for a schema `default` when it lists an attached catalog. It is there, but not in the list.
  for (const [schema, tables] of Object.entries({ default: {}, ...schemas })) {
    put(`namespaces/${schema}`, { namespace: [schema], properties: {} })
    put(`namespaces/${schema}/views`, { identifiers: [] })
    put(`namespaces/${schema}/tables`, { identifiers: Object.keys(tables).map((name) => ({ namespace: [schema], name })) })
    for (const name in tables) put(`namespaces/${schema}/tables/${name}`, tables[name])
  }
  await session.query(`ATTACH '' AS google (TYPE iceberg, URI '${FILES}google', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', READ_ONLY)`)
}

// The module is kept compressed, as hosts limit the size of a file: Cloudflare to 25 MiB. Some servers say so themselves, and the browser has unpacked it then.
async function compile(module) {
  if (module) return module
  const r = await fetch(new URL('./iceblood.wasm.gz', import.meta.url))
  if (!r.ok) throw new Error(`can't load ${r.url}: HTTP status ${r.status}`)
  const body = r.headers.get('content-encoding') ? r.body : r.body.pipeThrough(new DecompressionStream('gzip'))
  const made = await WebAssembly.compileStreaming(new Response(body, { headers: { 'content-type': 'application/wasm' } }))
  postMessage({ module: made })
  return made
}

const work = {
  // `module` is the engine of a worker before this one, if there was one. `files` are pairs of a name and a File. `setup` are statements that make the tables of the notebook. Those that fail don't keep the others from working.
  async open({ module, setup, files }) {
    session = await Session.open(await compile(module), { memory: 1500, cache: 200 })
    await attach().catch((e) => console.error(e))
    for (const file of files) session.addFile(...file)
    for (const sql of setup) await session.query(sql).catch((e) => console.error(e))
    session.attend((bytes) => postMessage({ said: bytes }, [bytes.buffer]))
  },
  add: ({ file }) => session.addFile(...file),
  ask: ({ json }) => session.ask(json),
}

onmessage = async ({ data }) => {
  try {
    await work[data.op](data)
  } catch (e) {
    postMessage({ failed: e.message, opening: data.op === 'open' })
  }
}
