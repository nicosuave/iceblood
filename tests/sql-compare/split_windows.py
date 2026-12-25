"""split_windows.py BIN SEED N: chains of windows over a million wide rows whose narrow columns don't fit in memory either, so that they are split once by the
partition keys that all windows of the chain have, against DuckDB. Keys with NULLs, NaN and both zeros, one partition with a third of the rows, keys that a
projection renames, replaces or computes between the windows, partitions of the later windows by results of the earlier ones, and results in later
expressions. A query's rows are compared by totals that tie each value to its row. The last line says how many chains ran on pieces."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
db = duckdb.connect(config={'memory_limit': '4GB', 'threads': 3}); D = tempfile.TemporaryDirectory(prefix='split-windows-')
ROWS = C([600_000, 1_000_000, 1_400_000]); MANY = C([40, 3000, ROWS // 5])
db.execute(f"""copy (select i, case when hash(i, 1) % 3 = 0 then 7 when hash(i, 1) % 50 = 1 then null else hash(i, 2) % {MANY} end::bigint u, case when hash(i, 3) % 20 > 0 then 's' || (hash(i, 3) % {MANY * 2}) end s,
  (hash(i, 4) % 12)::int g, case hash(i, 5) % 9 when 0 then 'nan'::double when 1 then -0.0 when 2 then 0.0 when 3 then null else (hash(i, 5) % 300) / 4.0 end f, (hash(i, 6) % 1000)::int - 500 v, date '2026-01-01' + (hash(i, 7) % 200)::int d,
  case when hash(i, 8) % 6 > 0 then md5((hash(i, 8) % 50000)::varchar) end t, md5(i::varchar) || repeat('w', (i % 90)::int) w0, 'text ' || i % 31 || md5((i * 7)::varchar) w1, (i::hugeint * 1000000000000000000000)::decimal(38, 0) h,
  [i % 5, null, i % 3] l from range({ROWS}) r(i)) to '{D.name}/t.parquet' (row_group_size {C([20000, 122880])})""")
KEYS = ['u', 's', 'g', 'f', 'd', 'k']


def call(common, made):
    keys = common + (R.sample([k for k in KEYS if k not in common], C([0, 0, 1])) if R.random() < .6 else [])
    flags = [n for n, t in made if t == 'flag']
    if flags and R.random() < .25: keys.append(C(flags))
    if R.random() < .05: keys = []
    R.shuffle(keys); part = f'partition by {", ".join(keys)}' if keys else ''
    order = C(['i', 'v desc, i', 't nulls first, i', 'd, i', 'f desc nulls last, i', 'h desc'] + [f'{n} desc, i' for n, t in made if t == 'number'])
    n = C(['v', 'i', 'g'] + [n for n, t in made if t == 'number']); x = C(['t', 't', 's', 'w1'] + [n for n, t in made if t == 'text'])
    return C([
        lambda: (f'row_number() over ({part} order by {order})', 'number'), lambda: (f'rank() over ({part} order by {C(["v", "d", "g"])})', 'number'),
        lambda: (f'sum({n}) over ({part} order by {order} rows between {C(["unbounded", "3"])} preceding and current row)::bigint', 'number'),
        lambda: (f'{C(["min", "max", "count"])}({n}) over ({part})', 'number'), lambda: (f'{C(["min", "max"])}({x}) over ({part})', 'text'),
        lambda: (f'{C(["lag", "lead"])}({x}{C(["", ", 3"])}) over ({part} order by {order})', 'text'), lambda: (f'first_value({x}) over ({part} order by {order})', 'text'),
        lambda: (f'{n} - lag({n}, 1, 0) over ({part} order by {order})', 'number'), lambda: (f'{n} > avg(v) over ({part})', 'flag'), lambda: (f'count(*) over ({part}) > {C([2, 30, 400])}', 'flag'),
        lambda: (f"coalesce(lag({x}) over ({part} order by {order}), 'none') || right({x}, 2)", 'text')])()


def query():
    common = R.sample(KEYS, C([1, 1, 1, 2])); made = []; q = f"(select *, (hash % 97)::int k from (select *, i % 1009 hash from '{D.name}/t.parquet'){C(['', '', ' where v % 7 <> 0'])})"
    for level in range(C([2, 2, 3, 4])):
        items = [(f'c{level}{j}', *call(common, made)) for j in range(C([1, 1, 2]))]
        q = f"(select *, {', '.join(f'{e} {n}' for n, e, _ in items)} from {q})"; made += [(n, t) for n, _, t in items]
        if R.random() < .35:
            k = C(common)
            new = {'u': C(['u + 1', 'u % 1000', 'u']), 's': C(['upper(s)', "coalesce(s, 'none')", 'left(s, 3)']), 'g': C(['g % 5', '-g']), 'f': C(['f + 0', 'abs(f)', 'f']), 'd': C(["d + 1", "date_trunc('month', d)::date"]), 'k': C(['k // 2', 'k'])}[k]
            q = f'(select * replace ({new} as {k}) from {q})'
        if R.random() < .15 and made: q = f'(select * from {q} where {C(["c00 is not null", "v > -400", "i % 5 > 0"])})'
    outs = R.sample(['w0', 'w1', 'h', 't', 's', 'f', 'u'], C([1, 2, 4])) + [n for n, _ in made]; types = dict(made)
    sums = ['count(*)', 'sum(i)']
    for o in outs:
        if types.get(o) == 'number' or o in 'u': sums.append(f'sum(({o})::hugeint * (i % 1009))')
        elif types.get(o) == 'flag': sums.append(f'sum(i) filter ({o})')
        elif o == 'f': sums.append('sum(i) filter (isnan(f)), sum((case when not isnan(f) then f * 4 end)::bigint * (i % 13))')
        elif o == 'h': sums.append('sum(h // 1000000000000000000000 * (i % 7))::hugeint')
        else: sums += [f'sum((ascii({o}) * 7 + ascii(right({o}, 3)) + length({o})) * (i % 1009))', f'count({o})', f'max({o})']
    return f'select i % 4 p, {", ".join(sums)} from {q} group by 1 order by 1'


bad = refused = pieces = tight = 0
for _ in range(N):
    q = query()
    try: want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
    except duckdb.Error as e: refused += 1; print('refused', str(e)[:200]) if refused < 3 else 0; continue
    how = C([['--memory', '25'], ['--memory', '40'], ['--memory', '40', '--workers', '1'], ['--memory', '70'], ['--memory', '120'], ['--memory', '200'], []])
    try: r = subprocess.run([BIN, '--no-init', '--profile', *how, q], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired: bad += 1; print('BAD, over 2 minutes', how, q, flush=True); continue
    pieces += 'windows by pieces with whole partitions' in r.stderr
    got = list(csv.reader(io.StringIO(r.stdout)))[1:]
    if r.returncode and 'memory' in r.stderr: tight += 1; print('memory', how, r.stderr[-200:].strip())
    elif r.returncode or got != want: bad += 1; print('BAD', how, q, r.stderr[-300:] if r.returncode else '', [(x, y) for x, y in zip(got, want) if x != y][:1], flush=True)
print(f'{SEED}: {N} queries of {ROWS} rows, {bad} bad, {pieces} by pieces, {tight} with too little memory, {refused} refused by DuckDB'); sys.exit(bad > 0)
