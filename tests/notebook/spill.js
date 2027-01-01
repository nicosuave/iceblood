// A separate web_ask for each operation, including those that need an earlier cell's spill files.
async (suspend) => {
  const { Session } = await import('/session.js')
  const body = (await fetch('/iceblood.wasm.gz')).body.pipeThrough(new DecompressionStream('gzip'))
  const module = await WebAssembly.compile(await new Response(body).arrayBuffer())
  const session = await Session.open(module, { memory: 32, cache: 1, suspend })
  try {
    let reply
    session.attend((bytes) => {
      const newline = bytes.indexOf(10)
      const n = parseInt(new TextDecoder().decode(bytes.subarray(0, newline)), 10)
      reply = JSON.parse(new TextDecoder().decode(bytes.subarray(newline + 1, newline + 1 + n)))
    })
    const ask = async (request, kind) => {
      reply = null
      await session.ask(JSON.stringify(request))
      if (!reply?.[kind] || reply[kind].what) throw new Error(JSON.stringify(reply))
      return reply[kind]
    }
    // Each uncompressed column alone exceeds the 8 MB that the desk keeps resident.
    const ids = []
    for (const id of [1, 2]) {
      const { table } = await ask({ Run: { id, text: `select range + ${id} as n from range(1200000)`, effect: 'Reads' } }, 'Done')
      if (!table.result || table.rows !== 1200000) throw new Error(JSON.stringify(table))
      ids.push(table.result)
    }
    await ask({ Run: { id: 3, text: 'select 42', effect: 'Reads' } }, 'Done')
    for (const [i, result] of ids.entries()) {
      const span = { result, view_id: 0, row: 1199616, column: 0 }
      await ask({ Rows: { spans: [span] } }, 'Rows')
      const last = await ask({ Value: { ...span, row: 1199999, id: 4 } }, 'Value')
      if (last.value !== String(1200000 + i)) throw new Error(JSON.stringify(last))
      const view = await ask({ Arrange: { result, view_id: 1, instead: 0, filter: 'c0 <= 10', order: 'c0 desc' } }, 'Arranged')
      if (view.rows !== 10 - i) throw new Error(JSON.stringify(view))
      await session.ask(JSON.stringify({ Forget: { results: [result] } }))
    }
    return true
  } finally {
    session.close()
  }
}
