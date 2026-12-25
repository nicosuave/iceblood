// Rows of JavaScript as a file that the engine reads: a JSON object in each line, and SQL types for its columns.
const HUGE = 10n ** 38n
const LINES_BYTES = 1 << 16

/** A type is a name, `[type]` for a list, or a Map of the fields of a struct. `undefined` fits any. */
function typeOf(value, where) {
  switch (typeof value) {
    case 'undefined':
      return undefined
    case 'boolean':
      return 'BOOLEAN'
    case 'string':
      return 'VARCHAR'
    case 'number':
      return Number.isSafeInteger(value) ? 'BIGINT' : 'DOUBLE'
    case 'bigint':
      if (value <= -HUGE || value >= HUGE) throw new RangeError(`${where} has an integer of more than 38 digits`)
      return BigInt.asIntN(64, value) === value ? 'BIGINT' : 'HUGEINT'
    case 'object':
      if (value === null) return undefined
      if (value instanceof Date) {
        if (Number.isNaN(value.getTime())) throw new TypeError(`${where} has an invalid Date`)
        return 'TIMESTAMPTZ'
      }
      if (Array.isArray(value)) return [value.reduce((type, v) => common(type, typeOf(v, where), where), undefined)]
      if (isRecord(value)) return new Map(Object.entries(value).map(([k, v]) => [k, typeOf(v, `${where}.${k}`)]))
  }
  throw new TypeError(`${where} has a ${value.constructor?.name ?? typeof value}, which can't be registered`)
}

function isRecord(value) {
  const proto = Object.getPrototypeOf(value)
  return proto === null || proto === Object.prototype
}

const NUMBERS = ['BIGINT', 'HUGEINT', 'DOUBLE']

/** The type of values of both types. */
function common(a, b, where) {
  if (a === undefined || a === b) return b
  if (b === undefined) return a
  if (NUMBERS.includes(a) && NUMBERS.includes(b)) return NUMBERS[Math.max(NUMBERS.indexOf(a), NUMBERS.indexOf(b))]
  if (Array.isArray(a) && Array.isArray(b)) return [common(a[0], b[0], where)]
  if (a instanceof Map && b instanceof Map) {
    for (const [k, type] of b) a.set(k, common(a.get(k), type, `${where}.${k}`))
    return a
  }
  throw new TypeError(`${where} has values of different types, ${sqlType(a)} and ${sqlType(b)}`)
}

function sqlType(type) {
  if (type === undefined) return 'VARCHAR'
  if (Array.isArray(type)) return `${sqlType(type[0])}[]`
  if (type instanceof Map) return `STRUCT(${Array.from(type, ([k, t]) => `"${k.replaceAll('"', '""')}" ${sqlType(t)}`).join(', ')})`
  return type
}

/** The SQL types of the columns of `rows`, by name. */
export function columnsOf(rows) {
  if (!Array.isArray(rows)) throw new TypeError('rows are an array of objects')
  const types = new Map()
  for (const row of rows) {
    if (row === null || typeof row !== 'object' || Array.isArray(row)) throw new TypeError('rows are an array of objects')
    for (const name of Object.keys(row)) types.set(name, common(types.get(name), typeOf(row[name], `column ${name}`), `column ${name}`))
  }
  if (types.size === 0) throw new TypeError('rows without a column have no types: CREATE TEMP TABLE makes an empty table')
  return new Map(Array.from(types, ([name, type]) => [name, sqlType(type)]))
}

/** JSON, with bigints as numbers, and numbers that JSON hasn't as text, which the engine casts. */
function json(value) {
  if (value == null) return 'null'
  if (typeof value === 'bigint') return String(value)
  if (typeof value === 'number' && !Number.isFinite(value)) return `"${value}"`
  if (typeof value !== 'object' || value instanceof Date) return JSON.stringify(value)
  if (Array.isArray(value)) return `[${Array.from(value, json).join()}]`
  return `{${Object.entries(value).map(([k, v]) => `${JSON.stringify(k)}:${json(v)}`).join()}}`
}

/** The lines of the file, several in each string. */
export function* linesOf(rows) {
  let text = ''
  for (const row of rows) {
    text += `${json(row)}\n`
    if (text.length > LINES_BYTES) {
      yield text
      text = ''
    }
  }
  yield text
}

export const quoted = (text, mark) => mark + text.replaceAll(mark, mark + mark) + mark

/** The statement that makes the file at `path` the view `name`. `columns` are those of `columnsOf`. */
export function viewOf(name, path, columns) {
  const types = Array.from(columns, ([c, type]) => `${quoted(c, "'")}: ${quoted(type, "'")}`).join(', ')
  return `CREATE OR REPLACE TEMP VIEW ${quoted(name, '"')} AS SELECT * FROM read_json(${quoted(path, "'")}, format = 'newline_delimited', columns = {${types}})`
}
