// Workers around the two engines, each answering {op, arg} messages with Arrow IPC bytes in base64 and the time taken.
const base64 = (b) => { let s = ''; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768)); return btoa(s) }

const engines = {
  async iceblood({ session }) {
    const { Session, compile } = await import('/js/iceblood.js')
    const module = await compile('/iceblood.wasm')
    let s
    return {
      open: async () => { s?.close(); s = await Session.open(module, session) },
      query: async (sql) => await s.query(sql),
      add: async ([name, url]) => s.addFile(name, await (await fetch(url)).blob()),
    }
  },
  async duckdb({ bundle, ranges }) {
    const duckdb = await import('/duckdb.js')
    let worker, c
    return {
      open: async () => {
        worker?.terminate()
        worker = new Worker(`/duckdb/duckdb-browser-${bundle}.worker.js`)
        const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), worker)
        await db.instantiate(`/duckdb/duckdb-${bundle}.wasm`, bundle === 'coi' ? '/duckdb/duckdb-browser-coi.pthread.worker.js' : null)
        // By default it downloads whole files, which is faster than its range reads: those go one after the other.
        if (ranges) await db.open({ filesystem: { reliableHeadRequests: true, allowFullHTTPReads: false, forceFullHTTPReads: false } })
        c = await db.connect()
        await c._bindings.runQuery(c._conn, 'load parquet') // downloaded from extensions.duckdb.org, so not timed
      },
      // The message that AsyncDuckDB's own query() sends, without parsing the result.
      query: async (sql) => ({ arrow: await c._bindings.runQuery(c._conn, sql) }),
    }
  },
}

let engine
onmessage = async ({ data: { id, op, arg } }) => {
  try {
    if (op === 'start') { engine = await engines[arg.engine](arg); return postMessage({ id, ok: true }) }
    const t = performance.now()
    const r = await engine[op](arg)
    const ms = performance.now() - t
    postMessage({ id, ms, ok: r?.arrow ? base64(r.arrow) : r ?? true, stats: r?.stats })
  } catch (e) { postMessage({ id, error: String(e.message ?? e) }) }
}
