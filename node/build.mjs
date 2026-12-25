#!/usr/bin/env node
// build.mjs ICEBLOOD [FOLDER]: packs two npm packages into FOLDER (default dist/): iceblood, and the one with that binary in it for its
// system, such as iceblood-linux-x64. Needs npm.
//
//   pkg/version/stamp.sh blood build iceblood.main --release -o iceblood
//   node node/build.mjs ./iceblood && npm install dist/iceblood-*.tgz
import { execFileSync } from 'node:child_process'
import { chmodSync, copyFileSync, cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

// The ends of the packages' names. npm refuses new names with win32 in them as spam.
const SYSTEMS = ['linux-x64', 'linux-arm64', 'darwin-arm64', 'windows-x64']
const LICENSES = ['LICENSE', 'THIRD_PARTY_NOTICES.md']

const here = dirname(fileURLToPath(import.meta.url))
const root = dirname(here)

/** Which of SYSTEMS `program` is for. */
function systemOf(program) {
  const magic = program.readUInt32BE(0)
  if (magic === 0x7f454c46) return { 0x3e: 'linux-x64', 0xb7: 'linux-arm64' }[program.readUInt16LE(18)]
  if (magic === 0xcffaedfe) return { 0x01000007: 'darwin-x64', 0x0100000c: 'darwin-arm64' }[program.readUInt32LE(4)]
  if (magic >>> 16 === 0x4d5a) return 'windows-x64'
}

function pack(folder, made, out) {
  writeFileSync(join(folder, 'package.json'), `${JSON.stringify(made, null, 2)}\n`)
  for (const name of LICENSES) copyFileSync(join(root, name), join(folder, name))
  // npm is a script on Windows, which needs a shell. The arguments are quoted for that.
  execFileSync('npm', ['pack', '--silent', '--pack-destination', process.platform === 'win32' ? `"${out}"` : out], { cwd: folder, stdio: 'inherit', shell: process.platform === 'win32' })
}

if (!process.argv[2]) {
  console.error('usage: build.mjs ICEBLOOD [FOLDER]')
  process.exit(2)
}
const binary = resolve(process.argv[2])
const out = resolve(process.argv[3] ?? 'dist')
const system = systemOf(readFileSync(binary))
if (!SYSTEMS.includes(system)) throw new Error(`${binary} isn't a program for ${SYSTEMS.join(', ')}`)
mkdirSync(out, { recursive: true })

const { scripts, ...main } = JSON.parse(readFileSync(join(here, 'package.json'), 'utf8'))
const version = readFileSync(join(root, 'pkg/version/version.blood'), 'utf8').match(/NUMBER: str = "([^"]+)"/)[1]
const work = mkdtempSync(join(tmpdir(), 'iceblood-npm-'))
try {
  const client = join(work, 'iceblood')
  mkdirSync(client)
  for (const name of ['src', 'bin', 'README.md']) cpSync(join(here, name), join(client, name), { recursive: true })
  pack(client, { ...main, version, optionalDependencies: Object.fromEntries(SYSTEMS.map((s) => [`iceblood-${s}`, version])) }, out)

  const engine = join(work, 'engine')
  const [os, cpu] = system.split('-')
  const file = join(engine, 'bin', os === 'windows' ? 'iceblood.exe' : 'iceblood')
  mkdirSync(dirname(file), { recursive: true })
  copyFileSync(binary, file)
  chmodSync(file, 0o755)
  writeFileSync(join(engine, 'README.md'), `# iceblood-${system}\n\nThe engine of the [iceblood](https://www.npmjs.com/package/iceblood) package for ${system}. Install that one.\n`)
  const { homepage, repository, license } = main
  const made = { name: `iceblood-${system}`, version, description: `The iceblood SQL engine for ${system}`, homepage, repository, license, files: ['bin', ...LICENSES], os: [os === 'windows' ? 'win32' : os], cpu: [cpu] }
  pack(engine, os === 'linux' ? { ...made, libc: ['glibc'] } : made, out)
} finally {
  rmSync(work, { recursive: true, force: true })
}
