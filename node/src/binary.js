// Finds the engine's program. Each system's is in a package of its own, of which npm installs the one that fits.
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)

/** The program that ICEBLOOD_BINARY names or that npm installed, or undefined. */
export function bundled() {
  if (process.env.ICEBLOOD_BINARY) return process.env.ICEBLOOD_BINARY
  try {
    return require.resolve(`iceblood-${process.platform}-${process.arch}/bin/iceblood${process.platform === 'win32' ? '.exe' : ''}`)
  } catch {
    return undefined
  }
}

export const MISSING =
  `there is no engine for ${process.platform}-${process.arch}: it comes with the optional dependency iceblood-${process.platform}-${process.arch}, ` +
  'which exists for linux-x64 and linux-arm64 with glibc, darwin-arm64, and win32-x64. ICEBLOOD_BINARY can name another build'
