// Queries beside each other in one engine, over files that take the server 0.4 s each time: see page.py.
async (suspend) => {
  const { Session } = await import('/session.js')
  const body = (await fetch('/iceblood.wasm.gz')).body.pipeThrough(new DecompressionStream('gzip'))
  const session = await Session.open(await WebAssembly.compile(await new Response(body).arrayBuffer()), { memory: 400, cache: 100, suspend })
  const same = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}: ${JSON.stringify(got)} instead of ${JSON.stringify(want)}`) }
  const heard = []
  let lanes
  session.attend((bytes) => {
    const newline = bytes.indexOf(10)
    const n = parseInt(new TextDecoder().decode(bytes.subarray(0, newline)), 10)
    const [kind, it] = Object.entries(JSON.parse(new TextDecoder().decode(bytes.subarray(newline + 1, newline + 1 + n))))[0]
    if (kind === 'Ready') lanes = it.lanes
    heard.push({ kind, ...it })
  }, 4)
  const run = (id, text, effect = 'Reads') => session.ask(JSON.stringify({ Run: { id, text, effect } }))
  const of = (id) => heard.find((m) => (m.kind === 'Done' || m.kind === 'Failed') && m.id === id)
  // Without JSPI, only a worker can read from the network, and this is none.
  const slow = (name) => !suspend ? 'select count(*), sum(range) from range(1000)' : `select count(*), sum(n) from read_csv('${location.origin}/slow/${name}.csv')`
  try {
    same(lanes, suspend ? 4 : 1, 'lanes')
    // A query that needs nothing of the network passes those that wait.
    await Promise.all([run(1, slow('a')), run(2, slow('b')), run(3, slow('c')), run(4, 'select 42')])
    for (const id of [1, 2, 3, 4]) same(of(id).kind, 'Done', `run ${id}`)
    if (suspend) same(heard.find((m) => m.kind === 'Done').id, 4, 'the first to end')
    // All see what the session has, and what changes in it.
    await run(5, 'set variable wanted = 41', 'Repeats')
    const big = (k) => `select range + getvariable('wanted') as n from range(${20000 + k})`
    await Promise.all([run(6, slow('d')), run(7, big(0)), run(8, big(1)), run(9, big(2))])
    // Results are asked for where they are.
    const ids = [7, 8, 9].map((id) => of(id).table.result)
    same(new Set(ids).size, 3, 'numbers of results')
    for (const [k, result] of ids.entries()) {
      await session.ask(JSON.stringify({ Value: { id: 20 + k, result, view_id: 0, row: 19999 + k, column: 0 } }))
      same(heard.at(-1), { kind: 'Value', id: 20 + k, value: String(20040 + k) }, 'a value')
    }
    await session.ask(JSON.stringify({ Forget: { results: ids } }))
    // One that is stopped leaves the others alone, and its lane goes on.
    if (suspend) {
      const both = [run(10, slow('e')), run(11, slow('f'))]
      await new Promise((r) => setTimeout(r, 100))
      session.ask(JSON.stringify({ Stop: { id: 10 } }))
      await Promise.all(both)
      same([of(10).kind, of(10).what.includes('interrupted'), of(11).kind], ['Failed', true, 'Done'], 'a stop')
      if (of(10).us > 300_000) throw new Error('a stop took too long')
    }
    // A setting goes past a query that runs, which doesn't see it.
    if (suspend) {
      const old = run(16, `select range + getvariable('wanted') + 0 * (select count(*) from read_csv('${location.origin}/slow/g.csv')) as n from range(20000)`)
      await run(17, 'set variable wanted = 1000', 'Repeats')
      same(of(16), undefined, 'a setting')
      await Promise.all([old, run(18, big(0))])
      const cells = []
      for (const id of [16, 18]) {
        await session.ask(JSON.stringify({ Value: { id: 30, result: of(id).table.result, view_id: 0, row: 0, column: 0 } }))
        cells.push(Number(heard.at(-1).value))
      }
      same(cells, [41, 1000], 'what the query and the next one see')
    }
    // A session that can't have another beside it, such as one with a seed, answers alone.
    await run(12, 'select setseed(0.5)', 'Changes')
    await Promise.all([run(13, 'select 13'), run(14, slow('h')), run(15, 'select nope')])
    same([13, 14, 15].map((id) => of(id).kind), ['Done', 'Done', 'Failed'], 'a seed')
    return true
  } finally {
    session.close()
  }
}
