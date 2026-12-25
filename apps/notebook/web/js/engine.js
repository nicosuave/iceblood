// The engine behind the notebook's page: one session, which answers the window's questions in the order they came.
import { Session, compile } from './iceblood.js'

let session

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
