// The engine behind the notebook's page: one session, which answers the window's questions in the order they came.
import { Session } from './session.js'

let session

// The module is kept compressed, as hosts limit the size of a file: Cloudflare to 25 MiB. Some servers say so themselves, and the browser has unpacked it then.
async function compile() {
  const r = await fetch(new URL('./iceblood.wasm.gz', import.meta.url))
  if (!r.ok) throw new Error(`can't load ${r.url}: HTTP status ${r.status}`)
  const body = r.headers.get('content-encoding') ? r.body : r.body.pipeThrough(new DecompressionStream('gzip'))
  return WebAssembly.compileStreaming(new Response(body, { headers: { 'content-type': 'application/wasm' } }))
}

const work = {
  // `files` are pairs of a name and a File. `setup` are statements that make the tables of the notebook. Those that fail don't keep the others from working.
  async open({ setup, files }) {
    session = await Session.open(await compile(), { memory: 1500, cache: 200 })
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
