// Finds the engine's program. Each system's is in a package of its own, of which npm installs the one that fits.
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)

// npm refuses new names with win32 in them as spam, so that system's package says windows.
const PACKAGE = `iceblood-${process.platform === 'win32' ? 'windows' : process.platform}-${process.arch}`

/** The program that ICEBLOOD_BINARY names or that npm installed, or undefined. */
export function bundled() {
  if (process.env.ICEBLOOD_BINARY) return process.env.ICEBLOOD_BINARY
  try {
    return require.resolve(`${PACKAGE}/bin/iceblood${process.platform === 'win32' ? '.exe' : ''}`)
  } catch {
    return undefined
  }
}

export const MISSING =
  `there is no engine for ${process.platform}-${process.arch}: it comes with the optional dependency ${PACKAGE}, ` +
  'which exists for linux-x64 and linux-arm64 with glibc, darwin-arm64, and windows-x64. ICEBLOOD_BINARY can name another build'
