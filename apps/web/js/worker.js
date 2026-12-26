// The worker behind `Client` in iceblood.js: one session, whose statements run in the order they came.
import { Session, compile } from './session.js'

let session

const work = {
  async open({ module, ...options }) {
    session = await Session.open(module instanceof WebAssembly.Module ? module : await compile(module), options)
  },
  query: ([sql, values, paged]) => session.query(sql, values, paged),
  read: ([cursor, cancel]) => session.read(cursor, cancel),
  show: ([sql, limit]) => session.show(sql, limit),
  addFile: ([name, data]) => session.addFile(name, data),
  removeFile: (name) => session.removeFile(name),
}

onmessage = async ({ data: { id, op, arg } }) => {
  try {
    const answer = await work[op](arg)
    postMessage({ id, answer }, answer?.arrow ? [answer.arrow.buffer] : [])
  } catch (e) {
    const { name, message, sqlstate, line, column } = e
    postMessage({ id, error: { name, message, sqlstate, line, column } })
  }
}
