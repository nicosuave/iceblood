// JavaScript values as parameters, and Arrow columns as JavaScript values.
import * as arrow from 'apache-arrow'

const { Type } = arrow

// ---- Parameters ----

const HUGE = 10n ** 38n

function decimal128(value) {
  return Uint32Array.from([0n, 32n, 64n, 96n], (shift) => Number(BigInt.asUintN(32, value >> shift)))
}

function vector(value, number) {
  switch (typeof value) {
    case 'boolean':
      return arrow.vectorFromArray([value], new arrow.Bool())
    case 'string':
      return arrow.vectorFromArray([value], new arrow.Utf8())
    case 'number':
      if (Number.isSafeInteger(value) && !Object.is(value, -0)) return arrow.vectorFromArray([BigInt(value)], new arrow.Int64())
      return arrow.vectorFromArray([value], new arrow.Float64())
    case 'bigint':
      if (BigInt.asIntN(64, value) === value) return arrow.vectorFromArray([value], new arrow.Int64())
      if (value <= -HUGE || value >= HUGE) throw new RangeError(`parameter ${number} has more than 38 digits`)
      return arrow.vectorFromArray([decimal128(value)], new arrow.Decimal(0, 38, 128))
  }
  if (value == null) return arrow.vectorFromArray([null], new arrow.Null())
  if (value instanceof Date) {
    if (Number.isNaN(value.getTime())) throw new TypeError(`parameter ${number} is an invalid Date`)
    return arrow.vectorFromArray([value], new arrow.TimestampMillisecond('UTC'))
  }
  throw new TypeError(`parameter ${number} is of type ${value.constructor?.name ?? typeof value}, which can't be a parameter`)
}

/** An Arrow stream of one row, whose column k is parameter k. */
export function encode(values = []) {
  if (!Array.isArray(values)) throw new TypeError('parameters are an array, for ? or $1 in the SQL')
  if (values.length === 0) return new Uint8Array()
  const columns = Array.from(values, (v, i) => vector(v, i + 1).data[0])
  const fields = columns.map((c, i) => new arrow.Field(String(i + 1), c.type, true))
  const row = arrow.makeData({ type: new arrow.Struct(fields), length: 1, nullCount: 0, children: columns })
  return arrow.tableToIPC(new arrow.Table([new arrow.RecordBatch(new arrow.Schema(fields), row)]), 'stream')
}

// ---- Results ----

const DAY_MS = 86_400_000
const TWO_32 = 2 ** 32
const HEX = Array.from({ length: 256 }, (_, i) => i.toString(16).padStart(2, '0'))
/** The upper half of 64 bits, below which a number is exact. */
const SAFE_HIGH = 2 ** 21
const UNITS = [1n, 1000n, 1_000_000n, 1_000_000_000n] // of a second, by Arrow's TimeUnit

/** `row[name] = value`, for any name. */
export function put(row, name, value) {
  if (name === '__proto__') Object.defineProperty(row, name, { value, enumerable: true, configurable: true, writable: true })
  else row[name] = value
}

function safe(v) {
  const n = Number(v)
  if (!Number.isSafeInteger(n)) throw new RangeError(`${v} can't be a number without losing digits: connect without bigint: false, or cast it to DOUBLE or VARCHAR`)
  return n
}

/** Value `i` of 128-bit integers: a number where that is exact, which is faster, and a bigint otherwise. */
function int128(words, i) {
  const [a, b, c, d] = [words[4 * i], words[4 * i + 1], words[4 * i + 2], words[4 * i + 3]]
  if (c === 0 && d === 0 && b < SAFE_HIGH) return b * TWO_32 + a
  return BigInt.asIntN(128, (BigInt(d) << 96n) | (BigInt(c) << 64n) | (BigInt(b) << 32n) | BigInt(a))
}

function decimalText(n, scale) {
  if (scale === 0) return String(n)
  const digits = String(n < 0 ? -n : n).padStart(scale + 1, '0')
  return `${n < 0 ? '-' : ''}${digits.slice(0, -scale)}.${digits.slice(-scale)}`
}

function date(v, unit) {
  const n = Number(v)
  if (unit === arrow.TimeUnit.SECOND) return new Date(n * 1000)
  if (Number.isSafeInteger(n)) return new Date(Math.floor(n / Number(UNITS[unit] / 1000n)))
  const [per, rest] = [UNITS[unit] / 1000n, v % (UNITS[unit] / 1000n)]
  return new Date(Number(v / per) - (rest < 0n ? 1 : 0))
}

function timeText(v, unit) {
  const t = BigInt(v)
  const two = (n) => String(n).padStart(2, '0')
  const seconds = t / UNITS[unit]
  const rest = String(t % UNITS[unit]).padStart(unit * 3, '0').replace(/0+$/, '')
  return `${two(seconds / 3600n)}:${two((seconds / 60n) % 60n)}:${two(seconds % 60n)}${unit > 0 && rest ? `.${rest}` : ''}`
}

/** What reads the text between two offsets of UTF-8. */
function texts(values) {
  if (globalThis.Buffer) {
    const bytes = Buffer.from(values.buffer, values.byteOffset, values.length)
    return (from, to) => bytes.toString('utf8', from, to)
  }
  // In a browser, decoding everything at once is faster. The offsets hold for the text if all of it is ASCII.
  const decoder = new TextDecoder('utf-8', { ignoreBOM: true })
  const all = decoder.decode(values)
  return all.length === values.length ? (from, to) => all.slice(from, to) : (from, to) => decoder.decode(values.subarray(from, to))
}

function uuid(values, at) {
  let text = ''
  for (let k = 0; k < 16; k++) text += (k === 4 || k === 6 || k === 8 || k === 10 ? '-' : '') + HEX[values[at + k]]
  return text
}

/** Integers of 64 bits and more in SQL. Arrow has INTEGER inside of nested types as Int64, too. */
const WIDE = /^(U?BIGINT|U?HUGEINT)\b/

/** The SQL types inside of `STRUCT(a INTEGER, "b c" VARCHAR[])` or `MAP(VARCHAR, INTEGER)`. */
function inside(said) {
  const parts = []
  let [depth, name, start] = [0, false, 0]
  const from = said.indexOf('(') + 1
  const text = said.slice(from, said.lastIndexOf(')'))
  for (let i = 0; i <= text.length; i++) {
    const c = text[i]
    if (c === '"') name = !name
    else if (name) continue
    else if (c === '(') depth++
    else if (c === ')') depth--
    else if (c === undefined || (c === ',' && depth === 0)) {
      parts.push(text.slice(start, i).trim())
      start = i + 1
    }
  }
  if (said.startsWith('MAP')) return parts
  const types = parts.map((p) => p.replace(/^("([^"]|"")*"|\S+) /, ''))
  // Arrow has the number of a union's member first.
  return said.startsWith('UNION') ? ['UTINYINT', ...types] : types
}

/** What reads value `i` of `data`, if it isn't null. `said` is its SQL type. */
function reader(data, bigint, said) {
  const { type, values, valueOffsets: offsets } = data
  switch (type.typeId) {
    case Type.Null:
      return () => null
    case Type.Bool:
      return (i) => ((values[(data.offset + i) >> 3] >> ((data.offset + i) & 7)) & 1) === 1
    case Type.Int:
      return type.bitWidth === 64 && !(bigint && WIDE.test(said)) ? (i) => safe(values[i]) : (i) => values[i]
    case Type.Float:
      return (i) => values[i]
    case Type.Decimal: {
      if (type.bitWidth !== 128) break
      if (said.startsWith('DECIMAL')) return (i) => decimalText(int128(values, i), type.scale)
      // Arrow has no integers of 128 bits: HUGEINT comes as one of these.
      return bigint ? (i) => BigInt(int128(values, i)) : (i) => safe(int128(values, i))
    }
    case Type.Utf8: {
      const text = texts(values)
      return (i) => text(offsets[i], offsets[i + 1])
    }
    case Type.Binary:
      return (i) => values.slice(offsets[i], offsets[i + 1])
    case Type.FixedSizeBinary: {
      const width = type.byteWidth
      return width === 16 ? (i) => uuid(values, i * 16) : (i) => values.slice(i * width, (i + 1) * width)
    }
    case Type.Date:
      return type.unit === arrow.DateUnit.DAY ? (i) => new Date(values[i] * DAY_MS) : (i) => new Date(Number(values[i]))
    case Type.Timestamp:
      return (i) => date(values[i], type.unit)
    case Type.Time:
      return (i) => timeText(values[i], type.unit)
    case Type.Interval:
      if (type.unit !== arrow.IntervalUnit.MONTH_DAY_NANO) break
      return (i) => {
        const [months, days, low, high] = values.subarray(4 * i, 4 * i + 4)
        return { months, days, nanoseconds: (BigInt(high) << 32n) | BigInt(low >>> 0) }
      }
    case Type.List: {
      const all = cells(data.children[0], bigint, said.replace(/\[\d*\]$/, ''))
      return (i) => all.slice(offsets[i], offsets[i + 1])
    }
    case Type.Map: {
      const types = inside(said)
      const [keys, held] = data.children[0].children.map((c, k) => cells(c, bigint, types[k]))
      return (i) => {
        const made = new Map()
        for (let k = offsets[i]; k < offsets[i + 1]; k++) made.set(keys[k], held[k])
        return made
      }
    }
    case Type.Struct: {
      const types = inside(said)
      const fields = data.children.map((c, k) => [type.children[k].name, cells(c, bigint, types[k])])
      return (i) => {
        const made = {}
        for (const [name, held] of fields) put(made, name, held[i])
        return made
      }
    }
  }
  throw new TypeError(`${type} has no JavaScript value here: read the result with arrow()`)
}

/** The values of a column of a record batch. */
export function cells(data, bigint, said = '') {
  const read = reader(data, bigint, said)
  const made = new Array(data.length)
  if (data.nullCount > 0) for (let i = 0; i < made.length; i++) made[i] = data.getValid(i) ? read(i) : null
  else for (let i = 0; i < made.length; i++) made[i] = read(i)
  return made
}
