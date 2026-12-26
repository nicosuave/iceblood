// What a page does with the npm package iceblood-wasm. package.py bundles this in several ways and reads `window.done`.
import iceblood, { connect, defaultConnection, query, QueryError } from 'iceblood-wasm'
import { Table } from 'apache-arrow'

const text = (v) => JSON.stringify(v, (k, x) => (typeof x === 'bigint' ? `${x}n` : x instanceof Map ? ['Map', ...x] : x instanceof Uint8Array ? ['bytes', ...x] : Number.isNaN(x) || x === Infinity || x === -Infinity ? String(x) : x))
function same(got, want) {
  if (text(got) !== text(want)) throw new Error(`${text(got)?.slice(0, 500)} is not ${text(want).slice(0, 500)}`)
}
async function fails(work, what) {
  const e = await work().then(() => undefined, (e) => e)
  if (!e) throw new Error(`no failure, but wanted ${what}`)
  const ok = typeof what === 'string' ? e instanceof QueryError && e.sqlstate === what : e instanceof what
  if (!ok) throw new Error(`${e.name} ${e.sqlstate}: ${e.message}`)
  return e
}
const one = async (c, sql, parameters) => (await (await c.query(sql, parameters)).values())[0]
async function connected(options, work) {
  const c = await connect(options)
  try {
    return await work(c)
  } finally {
    await c.close()
  }
}

const checks = {
  // Run once before any other connection. Include worker startup, loading, compilation and decoding.
  firstQuery: () => connected({}, async (c) => same(await one(c, 'SELECT 42::int'), [42])),

  types: () =>
    connected({}, async (c) => {
      same(
        await one(
          c,
          "SELECT true, 1::int, 2::bigint, 170141183460469231731::hugeint, -5::hugeint, 1.25::decimal(5, 2), 1.5::float, 'é', 'x', '\\x01\\xff'::blob, date '2024-02-29', timestamp '2024-02-29 12:30:01.123456'," +
            " time '12:00:01.5', interval '1 month 2 days 3 seconds', '6ccd780c-baba-1026-9564-5b8c656024db'::uuid, null, [1::bigint, null], {'a': 1::bigint, 'b': ['x', 'é']}, map {'k': 2::int}",
        ),
        [
          true, 1, 2n, 170141183460469231731n, -5n, '1.25', 1.5, 'é', 'x', new Uint8Array([1, 255]), new Date('2024-02-29'), new Date('2024-02-29T12:30:01.123Z'),
          '12:00:01.5', { months: 1, days: 2, nanoseconds: 3000000000n }, '6ccd780c-baba-1026-9564-5b8c656024db', null, [1n, null], { a: 1n, b: ['x', 'é'] }, new Map([['k', 2]]),
        ],
      )
      // Several batches with nulls, of plain and of other text.
      for (const mark of ['v', '\ufeffé']) {
        const r = await c.query(`SELECT i, CASE WHEN i % 3 = 0 THEN '${mark}' || i END AS s FROM range(150001) r(i)`)
        const rows = await r.rows()
        same([r.rowCount, rows.length, r.columns, r.types], [150001, 150001, ['i', 's'], ['BIGINT', 'VARCHAR']])
        rows.forEach(({ i, s }, k) => { if (i !== BigInt(k) || s !== (k % 3 ? null : `${mark}${k}`)) throw new Error(`row ${k}: ${i} ${s}`) })
      }
    }),

  numbers: () =>
    connected({ bigint: false }, async (c) => {
      same(await (await c.query('SELECT count(*) AS n, sum(i) AS s FROM range(5) r(i)')).rows(), [{ n: 5, s: 10 }])
      await fails(async () => (await c.query('SELECT 9007199254740993')).rows(), RangeError)
    }),

  profiling: () =>
    connected({}, async (c) => {
      const [, text] = await one(c, 'explain (analyze, format json) select sum(i % 13) from range(1500000) r(i)')
      const { pipelines } = JSON.parse(text)
      if (!pipelines.some((p) => p.elapsed_ns > 0)) throw new Error(text)
      if (!pipelines.some((p) => p.steps.some((step) => step.workers_ns === null))) throw new Error(text)
    }),

  parameters: () =>
    connected({}, async (c) => {
      const at = new Date('2024-01-01T05:00:00.123Z')
      for (const v of [1n, -(2n ** 63n), 1.5, NaN, -Infinity, null, "it's", '', 'é\0', true, at]) same(await one(c, 'SELECT ?', [v]), [v])
      same(await one(c, 'SELECT $2 - $1, typeof($1), typeof($3)', [1, 5, 2.5]), [4n, 'BIGINT', 'DOUBLE'])
      same(await one(c, 'CREATE TEMP VIEW p AS SELECT i FROM range(3) r(i); SELECT count(*) FROM p WHERE i > ?', [0]), [2n])
      await fails(() => c.query('SELECT ?'), '42P02')
      await fails(() => c.query('SELECT 1', [1]), '08P01')
      await fails(() => c.query('SELECT ?', [{}]), TypeError)
      same(await one(c, 'SELECT 1::int'), [1])
    }),

  reading: () =>
    connected({}, async (c) => {
      const r = await c.query('SELECT i::int AS i FROM range(5) r(i)')
      same([await r.first(), await r.first()], [{ i: 0 }, { i: 1 }])
      same(await r.rows(), [{ i: 2 }, { i: 3 }, { i: 4 }])
      same([await r.rows(), await r.first()], [[], undefined])
      const seen = []
      for await (const { i } of await c.query('SELECT i::int AS i FROM range(1000000) r(i)')) {
        same(await one(c, 'SELECT ?::int', [i]), [i])
        if (seen.push(i) === 3) break
      }
      same(seen, [0, 1, 2])
      const table = await (await c.query('SELECT i FROM range(300000) r(i)')).arrow()
      if (!(table instanceof Table)) throw new Error('not a Table of the apache-arrow of the page')
      same([table.numRows, table.get(299999).i], [300000, 299999n])
      same((await (await c.query('SELECT 1 AS a WHERE false')).arrow()).schema.fields.map((f) => f.name), ['a'])
      const nothing = await c.query('SET threads = 1').catch(() => c.query(''))
      same([nothing.columns, nothing.rowCount, await nothing.rows()], [[], null, []])
      const all = await Promise.all(Array.from({ length: 20 }, (_, k) => one(c, 'SELECT ?::int', [k])))
      same(all, Array.from({ length: 20 }, (_, k) => [k]))
    }),

  cursors: () =>
    connected({ memory: 24, cacheMemory: 1 }, async (c) => {
      const pending = await c.query('select range as n from range(3000000) order by n desc')
      same(pending.rowCount, 3000000)
      const other = await c.query('select range from range(200000)')
      same(await other.first(), { range: 0n })
      await other.cancel()
      same(await other.first(), undefined)
      let count = 0
      for await (const batch of pending.batches()) {
        if (batch.numRows > 65536) throw new Error('unbounded batch')
        same(batch.get(0).n, BigInt(2999999 - count))
        count += batch.numRows
        if (count === batch.numRows) same(await one(c, 'select 99::int'), [99])
      }
      same(count, 3000000)
    }),

  files: () =>
    connected({}, async (c) => {
      const url = await c.addFile('a b.csv', new Blob(['a,b\n1,x\n2,y\n']))
      same(await one(c, `SELECT sum(a)::int, max(b) FROM '${url}'`), [3, 'y'])
      await c.removeFile('a b.csv')
      await fails(() => c.query(`SELECT * FROM '${url}'`), QueryError)
      const nation = new URL('/plain/nation.parquet', location.href).href
      same(await one(c, `SELECT count(*), max(n_name) FROM '${nation}'`), [25n, 'VIETNAM'])
      const at = new Date('2024-01-01T05:00:00.123Z')
      await c.register('my "rows"', [{ id: 1, big: 2n ** 70n, at, l: [1, 2.5], o: { a: 1 } }, { id: 2, s: 'é\n"' }])
      same(await (await c.query('SELECT * FROM "my ""rows""" ORDER BY id')).rows(), [
        { id: 1n, big: 2n ** 70n, at, l: [1, 2.5], o: { a: 1n }, s: null },
        { id: 2n, big: null, at: null, l: null, o: null, s: 'é\n"' },
      ])
      await c.register('my "rows"', Array.from({ length: 50000 }, (_, i) => ({ i })))
      same(await one(c, 'SELECT count(*), sum(i) FROM "my ""rows"""'), [50000n, 1249975000n])
      await c.unregister('my "rows"')
      await fails(() => c.query('SELECT * FROM "my ""rows"""'), QueryError)
      await fails(() => c.register('w', [{ a: 1 }, { a: 'x' }]), TypeError)
    }),

  errors: async () => {
    await connected({}, async (c) => {
      const e = await fails(() => c.query('SELECT 1;\nSELECT nope'), '42000')
      same([e.name, e.line, e.column], ['QueryError', 2, 8])
      await fails(() => c.query("CREATE TABLE t AS SELECT 1 AS a"), '25006')
      await fails(() => c.query('SELECT 1', [], { signal: AbortSignal.timeout(1) }), TypeError)
      const long = fails(() => c.query('SELECT count(*) FROM range(3000000) a(i), range(3000000) b(j) WHERE (i * j) % 7 = 3'), '08003')
      await new Promise((r) => setTimeout(r, 200))
      await c.close()
      await long
      same(c.closed, true)
      await fails(() => c.query('SELECT 1'), '08003')
      await c.close()
    })
    await fails(() => connect({ cache: 5 }), TypeError)
    await fails(() => connect({ module: '/nowhere.wasm' }), Error)
    await fails(() => connect({ module: '/' }), Error)
  },

  shared: async () => {
    same(await (await query('SELECT ? AS n', [1])).rows(), [{ n: 1n }])
    const [a, b] = await Promise.all([defaultConnection(), defaultConnection()])
    if (a !== b) throw new Error('two shared connections')
    await a.close()
    same(await (await iceblood.query('SELECT 2::int AS n')).first(), { n: 2 })
    await (await defaultConnection()).close()
  },

  withoutJspi: () => connected({ jspi: false }, async (c) => same(await one(c, `SELECT count(*) FROM '${new URL('/plain/nation.parquet', location.href).href}'`), [25n])),
}

const said = []
const only = new URLSearchParams(location.search).get('only')?.split(',') ?? Object.keys(checks)
for (const name of only) {
  const t = performance.now()
  try {
    await checks[name]()
    said.push([true, name, Math.round(performance.now() - t)])
  } catch (e) {
    said.push([false, name, `${e.stack ?? e}`])
  }
}
window.done = said
