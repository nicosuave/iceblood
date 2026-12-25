#!/usr/bin/env node
// The `iceblood` command, with the engine of the package.
import { spawn } from 'node:child_process'
import { bundled, MISSING } from '../src/binary.js'

const program = bundled()
if (!program) {
  console.error(`iceblood: ${MISSING}`)
  process.exit(1)
}
const engine = spawn(program, process.argv.slice(2), { stdio: 'inherit' })
engine.on('error', (e) => {
  console.error(`iceblood: can't start ${program}: ${e.message}`)
  process.exit(1)
})
// A terminal sends Ctrl-C to both processes, and the engine decides what it means.
process.on('SIGINT', () => {})
for (const signal of ['SIGTERM', 'SIGHUP']) process.on(signal, () => engine.kill(signal))
engine.on('exit', (code, signal) => {
  if (!signal) process.exit(code)
  process.removeAllListeners(signal)
  process.kill(process.pid, signal)
})
