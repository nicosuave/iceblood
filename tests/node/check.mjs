// check.mjs ICEBLOOD: the Node package over that binary, from the sources in node/. Needs `npm install` there. About 10 seconds.
//
// With `--installed` it checks the package installed in the current directory, and the engine in it, instead.
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { pathToFileURL } from 'node:url'

const installed = process.argv[2] === '--installed'
if (installed) delete process.env.ICEBLOOD_BINARY
else process.env.ICEBLOOD_BINARY = resolve(process.argv[2])
const url = installed
  ? pathToFileURL(createRequire(join(process.cwd(), 'x.js')).resolve('iceblood')).href
  : new URL('../../node/src/index.js', import.meta.url).href
const { connect, query, defaultConnection, QueryError } = await import(url)
const { Table } = await import(pathToFileURL(createRequire(url).resolve('apache-arrow').replace(/\.js$/, '.mjs')).href)

const scratch = mkdtempSync(join(tmpdir(), 'iceblood-check-'))
// The shared connection reads the user's startup file otherwise.
process.env.ICEBLOOD_INIT = join(scratch, 'init.sql')
writeFileSync(process.env.ICEBLOOD_INIT, '')

const LONG = 'SELECT count(*) FROM range(3000000) a(i), range(3000000) b(j) WHERE (i * j) % 7 = 3'

async function connected(options, work = options) {
  const c = await connect({ init: false, ...(work === options ? {} : options) })
  try {
    return await work(c)
  } finally {
    await c.close()
  }
}

const one = async (c, sql, parameters) => (await (await c.query(sql, parameters)).values())[0]
const fails = (work, sqlstate, message = /./) =>
  assert.rejects(work, (e) => {
    assert.ok(e instanceof QueryError, e.stack)
    assert.equal(e.sqlstate, sqlstate, e.message)
    assert.match(e.message, message)
    return true
  })

/** Runs a program that uses the package, and returns what it prints. */
function program(code, seconds = 20) {
  const text = `import { connect, query } from ${JSON.stringify(url)}\n${code}`
  const p = spawnSync(process.execPath, ['--input-type=module', '-e', text], { encoding: 'utf8', timeout: seconds * 1000 })
  assert.equal(p.stderr, '')
  assert.equal(p.status, 0, `status ${p.status}, ${p.signal}`)
  return p.stdout.trim()
}

const checks = {
  types: () =>
    connected(async (c) => {
      const row = await one(
        c,
        "SELECT true, 1::tinyint, 1::int, 2::bigint, 3::ubigint, 170141183460469231731::hugeint, -5::hugeint, 1.25::decimal(5, 2), -0.05::decimal(5, 2), 7::decimal(38, 0)," +
          " 1.5::float, 'é', '\\x01\\xff'::blob, date '2024-02-29', timestamp '2024-02-29 12:30:01.123456', timestamptz '2024-02-29 12:30:01+00', timestamp '1969-12-31 23:59:59.9995'," +
          " timestamp_ns '2024-02-29 12:30:01.999999999', time '12:00:01.5', interval '1 month 2 days 3 seconds', interval '-1 second', '6ccd780c-baba-1026-9564-5b8c656024db'::uuid, null",
      )
      assert.deepEqual(row, [
        true, 1, 1, 2n, 3n, 170141183460469231731n, -5n, '1.25', '-0.05', '7',
        1.5, 'é', new Uint8Array([1, 255]), new Date('2024-02-29'), new Date('2024-02-29T12:30:01.123Z'), new Date('2024-02-29T12:30:01Z'), new Date(-1),
        new Date('2024-02-29T12:30:01.999Z'), '12:00:01.5', { months: 1, days: 2, nanoseconds: 3000000000n }, { months: 0, days: 0, nanoseconds: -1000000000n }, '6ccd780c-baba-1026-9564-5b8c656024db', null,
      ])
      assert.deepEqual(await one(c, "SELECT [1::bigint, null], {'a': 1::bigint, 'b': ['x']}, map {'k': 2::bigint}, [{'at': [3::hugeint]}, null], []::int[], [true, false, null, true]"), [
        [1n, null], { a: 1n, b: ['x'] }, new Map([['k', 2n]]), [{ at: [3n] }, null], [], [true, false, null, true],
      ])
      // The types inside of nested ones, with names that look like types.
      assert.deepEqual(await one(c, `SELECT [1, 2], {'a': [{'x, y INTEGER)': 1, 'q"': 2::bigint}], 'BIGINT': 3, 'd': 4::decimal(9, 0)}, map {5: [6::hugeint]}, [7::decimal(38, 0)], [[8::utinyint]], union_value(a := 9::bigint)`), [
        [1, 2], { a: [{ 'x, y INTEGER)': 1, 'q"': 2n }], BIGINT: 3, d: '4' }, new Map([[5, [6n]]]), ['7'], [[8]], { '': 0, a: 9n },
      ])
      // Names that objects have already.
      const [odd] = await (await c.query(`SELECT 1::int AS "__proto__", 2::int AS "constructor", {'__proto__': 3::int, 'toString': 4::int, 'toArray': 5::int} AS s`)).rows()
      assert.deepEqual(Object.entries(odd).slice(0, 2), [['__proto__', 1], ['constructor', 2]])
      assert.deepEqual(Object.entries(odd.s), [['__proto__', 3], ['toString', 4], ['toArray', 5]])
      assert.equal(Object.getPrototypeOf(odd), Object.prototype)
      // Of the length of several batches, with nulls.
      const many = await (await c.query("SELECT i, CASE WHEN i % 3 = 0 THEN 'v' || i END AS s, i % 2 = 0 AS b, CASE WHEN i % 5 = 0 THEN [i, i + 1] END AS l FROM range(200001) r(i)")).rows()
      assert.equal(many.length, 200001)
      many.forEach(({ i, s, b, l }, k) => {
        assert.ok(i === BigInt(k) && s === (k % 3 ? null : `v${k}`) && b === (k % 2 === 0), k)
        assert.ok(k % 5 ? l === null : l.length === 2 && l[0] === i && l[1] === i + 1n, k)
      })
    }),

  numbers: () =>
    connected({ bigint: false }, async (c) => {
      const [row] = await (await c.query("SELECT count(*) AS n, sum(i) AS s, [max(i)] AS l, -3::hugeint AS h, 1.5::decimal(3, 1) AS d FROM range(5) r(i)")).rows()
      assert.deepEqual(row, { n: 5, s: 10, l: [4], h: -3, d: '1.5' })
      assert.equal(JSON.stringify(row), '{"n":5,"s":10,"l":[4],"h":-3,"d":"1.5"}')
      await assert.rejects(async () => (await c.query('SELECT 9007199254740993')).rows(), RangeError)
      await assert.rejects(async () => (await c.query('SELECT 9007199254740993::hugeint')).rows(), RangeError)
    }),

  parameters: () =>
    connected(async (c) => {
      const at = new Date('2024-01-01T05:00:00.123Z')
      const values = [1n, -(2n ** 63n), 1.5, NaN, -Infinity, 1e300, null, "it's", '', 'é\0', true, false, at, new Date(-1)]
      for (const v of values) assert.deepEqual(await one(c, 'SELECT ?', [v]), [v], String(v))
      assert.deepEqual(await one(c, 'SELECT ?::hugeint, ?::hugeint, ?', [2n ** 70n, -(2n ** 70n), undefined]), [2n ** 70n, -(2n ** 70n), null])
      assert.deepEqual(await one(c, 'SELECT $2 - $1, typeof($1), typeof($3)', [1, 5, 2.5]), [4n, 'BIGINT', 'DOUBLE'])
      // More than nine, whose names don't sort like numbers.
      const twelve = Array.from({ length: 12 }, (_, i) => i)
      assert.deepEqual(await one(c, `SELECT ${twelve.map(() => '?::int').join()}`, twelve), twelve)
      // Of a script, the last statement has them.
      assert.deepEqual(await one(c, 'CREATE TEMP TABLE p (n INT); INSERT INTO p VALUES (1), (2); SELECT * FROM p WHERE n > ?', [1]), [2])
      assert.deepEqual(await one(c, 'SELECT ? = timestamptz \'2024-01-01 05:00:00.123+00\', ? = timestamp \'2024-01-01 05:00:00.123\'', [at, at]), [true, true])
      await fails(() => c.query('SELECT ?'), '42P02')
      await fails(() => c.query('SELECT 1', [1]), '08P01')
      await assert.rejects(c.query('SELECT ?', [10n ** 38n]), RangeError)
      for (const v of [{}, [1], new Uint8Array(1), Symbol('x'), () => 1, new Date(NaN)]) await assert.rejects(c.query('SELECT ?', [v]), TypeError)
      await assert.rejects(c.query('SELECT $a', { a: 1 }), TypeError)
      await assert.rejects(c.query(5), TypeError)
      assert.deepEqual(await one(c, 'SELECT 1::int'), [1])
    }),

  errors: async () => {
    await connected(async (c) => {
      const e = await c.query('SELECT 1;\nSELECT nope').catch((e) => e)
      assert.deepEqual([e.name, e.sqlstate, e.line, e.column], ['QueryError', '42000', 2, 8])
      assert.match(e.message, /no column nope/)
      await assert.rejects(c.query("SELECT 'x'::int"), QueryError)
      await assert.rejects(c.query("SELECT * FROM '/nowhere/x.parquet'"), QueryError)
      const nothing = await c.query('')
      assert.deepEqual([nothing.columns, nothing.rowCount, await nothing.rows(), await nothing.first()], [[], null, [], undefined])
      assert.equal((await nothing.arrow()).numRows, 0)
      await c.close()
      await c.close()
      assert.ok(c.closed)
      await fails(() => c.query('SELECT 1'), '08003', /closed/)
      await fails(() => c.register('x', [{ a: 1 }]), '08003')
    })
    const bad = join(scratch, 'bad.sql')
    writeFileSync(bad, 'ATTACH nonsense')
    await assert.rejects(connect({ init: bad }), QueryError)
    await assert.rejects(connect({ cache_memory: 5 }), TypeError)
    await fails(() => connect({ init: false, workers: 'many' }), '08006', /--workers needs a number/)
    const before = process.env.ICEBLOOD_BINARY
    process.env.ICEBLOOD_BINARY = '/nowhere/iceblood'
    await fails(() => connect(), '08006', /can't start/)
    if (before) process.env.ICEBLOOD_BINARY = before
    else delete process.env.ICEBLOOD_BINARY
  },

  reading: () =>
    connected(async (c) => {
      const r = await c.query('SELECT i::int AS i FROM range(10) r(i)')
      assert.deepEqual([r.rowCount, r.columns, r.types], [10, ['i'], ['INTEGER']])
      assert.deepEqual([await r.first(), await r.first()], [{ i: 0 }, { i: 1 }])
      assert.deepEqual((await r.rows()).map((x) => x.i), [2, 3, 4, 5, 6, 7, 8, 9])
      assert.deepEqual([await r.rows(), await r.first()], [[], undefined])
      // A result outlives the statements after it.
      const many = await c.query('SELECT i FROM range(1000000) r(i)')
      await many.first()
      assert.deepEqual(await one(c, 'SELECT 7::int'), [7])
      let n = 1
      for await (const row of many) assert.equal(row.i, BigInt(n++))
      assert.equal(n, 1000000)
      // Queries inside of a loop, and leaving one.
      const outer = await c.query('SELECT i FROM range(100000000) r(i)')
      const seen = []
      for await (const { i } of outer) {
        seen.push(i)
        if (seen.length === 3) break
      }
      const t = performance.now()
      assert.deepEqual(await one(c, 'SELECT 8::int'), [8])
      assert.ok(performance.now() - t < 5000)
      assert.deepEqual([seen, await outer.rows()], [[0n, 1n, 2n], []])
      for await (const { i } of await c.query('SELECT i FROM range(3) r(i)')) assert.deepEqual(await one(c, 'SELECT ? + 1', [i]), [i + 1n])
      for await (const batch of (await c.query('SELECT i FROM range(100000000) r(i)')).batches()) {
        assert.ok(batch.numRows > 0)
        break
      }
      const table = await (await c.query("SELECT i, i::varchar AS s FROM range(300000) r(i)")).arrow()
      assert.ok(table instanceof Table && table.numRows === 300000 && table.get(299999).s === '299999')
      assert.equal((await (await c.query('SELECT * FROM range(0)')).arrow()).numRows, 0)
      const twice = await c.query('SELECT 1::int AS x, 2::int AS x')
      assert.deepEqual([twice.columns, await twice.values()], [['x', 'x'], [[1, 2]]])
      const part = await c.query('SELECT i FROM range(5) r(i)')
      await part.first()
      await assert.rejects(part.arrow(), TypeError)
      // Together: in order, and each with its own rows.
      const all = await Promise.all(Array.from({ length: 50 }, async (_, k) => (await c.query('SELECT i + ? AS n FROM range(1000) r(i)', [k])).rows()))
      all.forEach((rows, k) => assert.ok(rows.length === 1000 && rows.every((r, i) => r.n === BigInt(k + i)), k))
    }),

  /** A result larger than the memory limit comes in pieces, in order. */
  spilled: () =>
    connected({ memory: 300, workers: 2 }, async (c) => {
      const r = await c.query("SELECT (i * 7919) % 2000000 AS k, 'row ' || i AS s, [i] AS l, i::decimal(12, 2) AS d FROM range(2000000) r(i) ORDER BY k")
      let at = 0n
      for await (const batch of r.batches()) for (const k of batch.getChild('k').toArray()) if (k !== at++) assert.fail(`${k} at ${at}`)
      assert.equal(at, 2000000n)
    }),

  register: () =>
    connected(async (c) => {
      const at = new Date('2024-01-01T05:00:00.123Z')
      const rows = [
        { id: 1, big: 2n ** 70n, x: 1, s: '2024-01-01', at, ok: true, l: [1, 2.5], o: { a: 1, 'b"\'': 'x' }, none: null, 'odd "name\'': 1 },
        { id: 2n, big: 5, x: NaN, s: 'é\n"', ok: null, l: [], o: { c: [at] } },
        { id: 3, x: -Infinity, l: [null] },
      ]
      await c.register('my "rows"', rows)
      const r = await c.query('SELECT * FROM "my ""rows""" ORDER BY id')
      assert.deepEqual(r.types.slice(0, 7), ['BIGINT', 'HUGEINT', 'DOUBLE', 'VARCHAR', 'TIMESTAMP WITH TIME ZONE', 'BOOLEAN', 'DOUBLE[]'])
      const o = { a: null, 'b"\'': null, c: null }
      assert.deepEqual(await r.rows(), [
        { id: 1n, big: 2n ** 70n, x: 1, s: '2024-01-01', at, ok: true, l: [1, 2.5], o: { ...o, a: 1n, 'b"\'': 'x' }, none: null, 'odd "name\'': 1n },
        { id: 2n, big: 5n, x: NaN, s: 'é\n"', at: null, ok: null, l: [], o: { ...o, c: [at] }, none: null, 'odd "name\'': null },
        { id: 3n, big: null, x: -Infinity, s: null, at: null, ok: null, l: [null], o: null, none: null, 'odd "name\'': null },
      ])
      // Again under the same name, with rows for several chunks.
      await c.register('my "rows"', Array.from({ length: 50000 }, (_, i) => ({ i, text: `row ${i}` })))
      assert.deepEqual(await one(c, 'SELECT count(*), sum(i), max(text) FROM "my ""rows"""'), [50000n, 1249975000n, 'row 9999'])
      const folder = readdirSync(tmpdir()).filter((f) => f.startsWith('iceblood-node-')).map((f) => join(tmpdir(), f))
      assert.ok(folder.some((f) => readdirSync(f).length === 1))
      await c.unregister('my "rows"')
      await assert.rejects(c.query('SELECT * FROM "my ""rows"""'), QueryError)
      for (const wrong of [5, 'x', [1], [[1]], [], [{}], [{ a: 1 }, { a: 'x' }], [{ a: new Uint8Array(1) }], [{ a: new Map() }]]) await assert.rejects(c.register('w', wrong), TypeError)
      await c.close()
      assert.ok(folder.some((f) => !existsSync(f)))
    }),

  tables: async () => {
    const folder = join(scratch, 'lake')
    await connected(async () => {})
    const [c, other] = await Promise.all([connect({ init: false, folder }), connect({ init: false, folder })])
    try {
      await c.query('CREATE TABLE shop.orders (id BIGINT, total DECIMAL(9, 2))')
      assert.deepEqual(await (await c.query('INSERT INTO shop.orders VALUES (?, ?::decimal(9, 2))', [1, '9.50'])).rows(), [{ Count: 1 }])
      await c.register('more', [{ id: 2, total: 1.5 }, { id: 3, total: null }])
      await c.query('INSERT INTO shop.orders SELECT * FROM more')
      const count = async (x) => (await one(x, 'SELECT count(*)::int FROM shop.orders'))[0]
      assert.equal(await count(other), 3)
      await assert.rejects(
        c.transaction(async (same) => {
          assert.equal(same, c)
          await c.query('DELETE FROM shop.orders WHERE id = 1')
          assert.deepEqual([c.inTransaction, await count(c), await count(other)], [true, 2, 3])
          throw new Error('mine')
        }),
        /mine/,
      )
      assert.deepEqual([c.inTransaction, await count(c)], [false, 3])
      assert.equal(await c.transaction(() => c.query('DELETE FROM shop.orders WHERE id = 1').then(() => 'made')), 'made')
      assert.deepEqual([await count(c), await count(other)], [2, 2])
      await c.query('BEGIN; DELETE FROM shop.orders')
      assert.ok(c.inTransaction)
      await c.rollback()
      await c.rollback()
      await c.commit()
      // Closing rolls back.
      await c.begin()
      await c.query('DELETE FROM shop.orders')
      await c.close()
      assert.equal(await count(other), 2)
    } finally {
      await Promise.all([c.close(), other.close()])
    }
  },

  cancel: () =>
    connected(async (c) => {
      for (let k = 0; k < 2; k++) {
        const t = performance.now()
        setTimeout(() => c.interrupt(), 200)
        await fails(async () => (await c.query(LONG)).rows(), '57014')
        await assert.rejects(async () => (await c.query(LONG, [], { signal: AbortSignal.timeout(200) })).rows(), { name: 'TimeoutError' })
        assert.ok(performance.now() - t < 10000)
        assert.deepEqual(await one(c, 'SELECT 1::int'), [1])
      }
      await assert.rejects(c.query('SELECT 1', [], { signal: AbortSignal.abort() }), { name: 'AbortError' })
      // One that waits for its turn doesn't stop the one before it.
      const waiting = new AbortController()
      let over = false
      const first = one(c, 'SELECT count(*)::int FROM range(100000000) r(i) WHERE i % 7 >= 0').finally(() => (over = true))
      const second = c.query('SELECT 1', [], { signal: waiting.signal })
      waiting.abort(new Error('mine'))
      await assert.rejects(second, /mine/)
      assert.ok(!over)
      assert.deepEqual(await first, [100000000])
      // While rows come.
      const rows = new AbortController()
      const r = await c.query('SELECT i FROM range(100000000) r(i)', [], { signal: rows.signal })
      await r.first()
      rows.abort()
      await assert.rejects(r.rows(), { name: 'AbortError' })
      // Closing doesn't wait for a statement.
      const lost = assert.rejects(c.query(LONG), QueryError)
      await sleep(200)
      const t = performance.now()
      await c.close()
      await lost
      assert.ok(performance.now() - t < 4000)
    }),

  /** Cancels at any moment of a statement, on more engines than there are cores: none gets lost. */
  load: () =>
    Promise.all(
      Array.from({ length: 12 }, () =>
        connected(async (c) => {
          for (const wait of [0, 1, 5, 20, 50, 100, 0, 2]) {
            const rows = wait % 2 === 0 ? c.query.bind(c, 'SELECT i FROM range(300000000) r(i)') : c.query.bind(c, LONG)
            const stop = new AbortController()
            const answer = assert.rejects(async () => (await rows([], { signal: stop.signal })).rows(), { name: 'AbortError' })
            await sleep(wait)
            stop.abort()
            const late = new AbortController()
            await Promise.race([answer.finally(() => late.abort()), sleep(20000, undefined, late).then(() => assert.fail(`no answer to a cancel after ${wait} ms`), () => {})])
          }
        }),
      ),
    ),

  shared: async () => {
    assert.deepEqual(await (await query('SELECT ? AS n', [1])).rows(), [{ n: 1n }])
    const [a, b] = await Promise.all([defaultConnection(), defaultConnection()])
    assert.equal(a, b)
    await a.close()
    const again = await Promise.all([1, 2, 3].map(async (n) => (await query('SELECT ? AS n', [n])).first()))
    assert.deepEqual(again, [{ n: 1n }, { n: 2n }, { n: 3n }])
    assert.notEqual(await defaultConnection(), a)
    await (await defaultConnection()).close()
  },

  /** A program ends by itself, with an idle connection, and takes the engine with it. */
  exit: async () => {
    assert.equal(program("console.log((await (await query('SELECT 5::int AS n')).first()).n)"), '5')
    const id = 'const [{ p }] = [{ p: 0 }]; '
    assert.equal(program(`${id}const r = await query('SELECT i::int AS i FROM range(1000000) r(i)'); console.log((await r.first()).i)`), '0')
    // Waiting keeps it alive.
    assert.equal(program("const c = await connect({ init: false }); const r = await c.query('SELECT count(*)::int AS n FROM range(200000000)'); console.log((await r.first()).n); await c.close()"), '200000000')
    program("const c = await connect({ init: false }); await c.register('x', [{ a: 1 }]); process.exit(0)")
    if (process.platform !== 'linux') return
    // Killed in the middle of a query. The engine is found by a folder that only it names.
    const mark = join(scratch, 'killed')
    const code = `import { connect } from ${JSON.stringify(url)}; const c = await connect({ init: false, folder: ${JSON.stringify(mark)} }); c.query(${JSON.stringify(LONG)}); setTimeout(() => console.log('ready'), 300)`
    const p = spawn(process.execPath, ['--input-type=module', '-e', code], { stdio: ['ignore', 'pipe', 'inherit'] })
    const engines = () =>
      readdirSync('/proc').filter((id) => {
        try {
          return /^\d+$/.test(id) && readFileSync(`/proc/${id}/cmdline`, 'utf8').includes(`pipe\0--no-init\0--folder\0${mark}\0`)
        } catch {
          return false // It has ended.
        }
      }).length
    try {
      await new Promise((resolve) => p.stdout.once('data', resolve))
      assert.equal(engines(), 1)
    } finally {
      p.kill('SIGKILL')
    }
    for (let i = 0; i < 100 && engines(); i++) await sleep(50)
    assert.equal(engines(), 0)
  },

  command: () => {
    const bin = new URL('../bin/iceblood.js', url)
    const run = (...args) => spawnSync(process.execPath, [bin.pathname.replace(/^\/(\w:)/, '$1'), ...args], { encoding: 'utf8' })
    assert.match(run('--version').stdout, /^iceblood \d/)
    assert.match(run('--no-init', 'SELECT 41 + 1 AS n').stdout, /42/)
    assert.notEqual(run('--no-init', 'SELECT nope').status, 0)
  },
}

let failed = 0
for (const [name, check] of Object.entries(checks)) {
  const t = performance.now()
  try {
    await check()
    console.log(`ok ${name}, ${((performance.now() - t) / 1000).toFixed(1)} s`)
  } catch (e) {
    failed++
    console.log(`FAILED ${name}`)
    console.error(e)
  }
}
rmSync(scratch, { recursive: true, force: true })
console.log(failed ? `${failed} failed` : 'all passed')
// Not by itself, since a check that failed can have left something running.
process.exit(failed ? 1 : 0)
