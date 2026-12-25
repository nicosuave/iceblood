// The engine behind the notebook's page: one session, which answers the window's questions in the order they came.
import { Session, compile } from './iceblood.js'

let session

const work = {
  // `files` are ArrayBuffers by name, each of which becomes a view that is called like it without its ending.
  async open({ files }) {
    session = await Session.open(await compile(), { memory: 1500, cache: 200 })
    for (const [name, bytes] of files) {
      const url = session.addFile(name, bytes)
      await session.query(`CREATE TEMP VIEW "${name.replace(/\.\w+$/, '')}" AS SELECT * FROM read_parquet('${url}')`)
    }
    session.attend((bytes) => postMessage({ said: bytes }, [bytes.buffer]))
  },
  ask: ({ json }) => session.ask(json),
}

onmessage = async ({ data }) => {
  try {
    await work[data.op](data)
  } catch (e) {
    postMessage({ failed: e.message, opening: data.op === 'open' })
  }
}
