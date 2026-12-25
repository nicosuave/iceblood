#!/usr/bin/env node
// build.mjs [MODULE [FOLDER]]: packs the npm package iceblood-wasm into FOLDER (default dist/), with that build of apps/web, by default
// the one that tests/wasm/all.sh writes. Needs npm.
//
//   tests/wasm/all.sh --no-check && node wasm/build.mjs && npm install dist/iceblood-wasm-*.tgz
import { execFileSync } from 'node:child_process'
import { chmodSync, copyFileSync, cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const root = dirname(here)
const engine = join(root, 'apps/web/js')

// What the package has besides its own sources: the engine's JavaScript, and what it shares with the package for Node.js.
const SHARED = [
  ...['iceblood.js', 'errors.js', 'session.js', 'worker.js', 'host.js'].map((name) => join(engine, name)),
  ...['result.js', 'values.js', 'register.js', 'types.d.ts'].map((name) => join(root, 'node/src', name)),
]

const module = resolve(process.argv[2] ?? join(engine, 'iceblood.wasm'))
const out = resolve(process.argv[3] ?? 'dist')
if (!WebAssembly.validate(readFileSync(module))) throw new Error(`${module} isn't a WebAssembly module`)
mkdirSync(out, { recursive: true })

const version = readFileSync(join(root, 'pkg/version/version.blood'), 'utf8').match(/NUMBER: str = "([^"]+)"/)[1]
const made = { ...JSON.parse(readFileSync(join(here, 'package.json'), 'utf8')), version }
const work = mkdtempSync(join(tmpdir(), 'iceblood-wasm-'))
try {
  const src = join(work, 'src')
  cpSync(join(here, 'src'), src, { recursive: true })
  for (const file of SHARED) copyFileSync(file, join(src, file.slice(dirname(file).length + 1)))
  copyFileSync(module, join(src, 'iceblood.wasm'))
  chmodSync(join(src, 'iceblood.wasm'), 0o644)
  copyFileSync(join(here, 'README.md'), join(work, 'README.md'))
  for (const name of ['LICENSE', 'THIRD_PARTY_NOTICES.md']) copyFileSync(join(root, name), join(work, name))
  writeFileSync(join(work, 'package.json'), `${JSON.stringify(made, null, 2)}\n`)
  execFileSync('npm', ['pack', '--silent', '--pack-destination', out], { cwd: work, stdio: 'inherit' })
} finally {
  rmSync(work, { recursive: true, force: true })
}
