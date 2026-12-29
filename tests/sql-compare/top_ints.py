# top_ints.py BIN SEED N [ROWS]: GROUP BY one to four integer, date and time keys, ORDER BY count(*) or a sum DESC LIMIT n, with sums and averages beside it, on Parquet files, with 1 to 16 workers.
# The keys are of every integer type and lie at its ends, around 0, below 0 or in a small span. Some have NULLs. Often the rows that come last have keys unlike the first ones: far outside
# their span, past 32 bits, or the first NULLs, after the workers froze their tables. Filters leave few rows of dictionary pages. Of groups that tie any will do: the deciding values must be
# DuckDB's in order, and each row one of its groups, none twice. For pkg/exec/groups.blood and count_bins.blood: run it on a build of tiny.sh too, with ROWS near 6000.
import csv, datetime, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 500_000
db = duckdb.connect(); bad = 0; tried = 0
ENDS = {'tinyint': (-2**7, 2**7 - 1), 'smallint': (-2**15, 2**15 - 1), 'integer': (-2**31, 2**31 - 1), 'bigint': (-2**63, 2**63 - 1), 'utinyint': (0, 2**8 - 1), 'usmallint': (0, 2**16 - 1), 'uinteger': (0, 2**32 - 1)}

def key(R, j, n):
    C = R.choice; typ = C(['integer', 'integer', 'bigint', 'bigint', 'smallint', *ENDS, 'date', 'timestamp', 'decimal(9, 2)', 'decimal(18, 0)', 'boolean'])
    m = C([1, 2, 50, 1000, 1023, 1024, 2047, 2048, 2049, n // 50 + 1, n // 3 + 1, n])
    way = C([f'hash(i, {j}) % {m}', f'hash(i, {j}) % {m}', f'least(hash(i, {j}) % {m}, hash(i, {j + 50}) % {m}, hash(i, {j + 90}) % {m})', f'i % {m}', f'(i // {C([1, 3, 100])}) % {m}'])
    v = f'({way})::hugeint'
    if typ == 'boolean': return f'({v}) % 2 = 0 as k{j}'
    if typ == 'date': return f"date '1970-01-01' + (({v}) % 90000 - {C([0, 45000, 700, 3])})::int as k{j}"
    if typ == 'timestamp': return f"make_timestamp((({v}) - {C([0, m // 2, m])})::bigint * {C([1, 1000000, 86400000000])}) as k{j}"
    lo, hi = ENDS.get(typ, (-10**7 + 1, 10**7 - 1) if typ == 'decimal(9, 2)' else (-10**18 + 1, 10**18 - 1))
    span = min(m, hi - lo + 1)
    start = C([lo, hi - span + 1, max(lo, -span // 2), max(lo, -span), max(lo, -1), 0 if span <= hi + 1 else lo])
    if hi - lo > 2**33: start = C([start, start, -2**31, 2**31 - 1 - span // 2, -2**31 - span // 2, 2**32 - 5])
    start = min(max(start, lo), hi - span + 1)
    x = f'({start}::hugeint + ({v}) % {span})'
    # Those that come later.
    if R.random() < .45:
        late = C([lo, hi, 0 if lo < 0 else 1, max(lo, min(hi, start + 2048)), max(lo, start - 513), min(hi, start + span), max(lo, min(hi, 2**31)), max(lo, -2**31 - 1), 'null'])
        x = f'case when o > {n * C([5, 7, 9]) // 10} and hash(o, {j + 9}) % {C([2, 40, 9000])} = 0 then {late} else {x} end'
    if R.random() < .2: x = f'case when hash(i, {j + 7}) % {C([2, 30, 5000])} = 0 then null else {x} end'
    return f"({x})::{typ} as k{j}"

def norm(row): return tuple('NULL' if v is None else str(v).lower() if isinstance(v, bool) else f'{v:.9g}' if isinstance(v, float) else str(v).rstrip('0') if isinstance(v, datetime.datetime) and v.microsecond else str(v) for v in row)

def told(s, floats): return tuple(f'{float(v):.9g}' if i in floats and v != 'NULL' else v for i, v in enumerate(s))

with tempfile.TemporaryDirectory(prefix='iceblood-ints-') as d:
    for s in range(SEED, SEED + N):
        R = random.Random(s); C = R.choice
        n = R.randint(ROWS // 4, ROWS * 2); nk = C([1, 2, 2, 2, 2, 3, 4]); files = C([1, 3]); keys = [key(random.Random(s * 9 + j), j, n) for j in range(nk)]
        if R.random() < .4: # A small key beside a large one, both without order, as packed pairs are.
            n = max(n, ROWS); lo = C([0, -1, -500, -2000, 2**31 - 1000, -2**31, 5]); small = f'{lo} + hash(i, 1) % {C([1, 1000, 1500, 2047, 2048, 5000])}'; large = f'(hash(i, 2) % {C([n // 5, 2000000, 2**32])})::bigint - {C([0, 1, 45000, 2**31])}'
            odd = C([(-1, -1), (0, -1), (0, 0), ('null', -1), (3000, 2**31), (-1, 2**32 - 1), (2**32 - 1, -1), (2048, 0), (-2**63, 2**63 - 1)]); when = f'o >= {n * C([0, 5, 9]) // 10} and o % {C([50, 1000, 40000])} = 0'
            keys = [f'(case when {when} then {o} else {k} end)::bigint' for o, k in zip(odd, (small, large))]; R.shuffle(keys); keys = [f'{k} as k{j}' for j, k in enumerate(keys)]; nk = 2
        again = C(['o', f'case when hash(o, 77) % 10 < {C([1, 2, 3, 6])} then (hash(o, 78) % {C([300, 5000])})::bigint else o end']) # Frequent groups among rare ones, for which workers freeze their tables.
        big = C([10, 30000, 2**31 - 1, 2**47, 2**48, 2**49, 2**60]); sparse = C([2, 40, 1000])
        for f in range(files):
            db.execute(f"""copy (select {', '.join(keys)}, o u, (hash(o, 31) % {C([2, 300])})::int a, case when hash(o, 32) % {C([7, 10**9])} = 0 then null else (hash(o, 33) % 1000)::smallint end b,
                ((hash(o, 34) % 1000)::hugeint * {big} // 1000 - {C([0, big // 2])})::bigint c, (hash(o, 35) % {sparse})::int w, case when hash(o, 36) % {sparse} = 0 then 'x' || o % 90 else '' end t
                from (select o, {again} i from range({n * f // files}, {n * (f + 1) // files}) t(o))) to '{d}/{f}.parquet' (row_group_size {C([2048, 20000, 122880])}, compression {C(['zstd', 'snappy'])})""")
        src = '[' + ', '.join(f"'{d}/{f}.parquet'" for f in range(files)) + ']'
        names = [f'k{j}' for j in range(nk)]; R.shuffle(names)
        extra = R.sample(['sum(a)', 'sum(b)', 'avg(b)', 'sum(c)', 'sum(w)', 'min(c)', 'max(u)', 'count(b)', 'avg(a)', 'sum(a) filter (where w = 0)'], C([0, 0, 2, 3, 4]))
        by = C(['count(*)'] * 5 + ['sum(a)', 'sum(c)', 'count(b)']); where = C(['', '', '', 'where w = 1', "where t <> ''", 'where a = 1', f'where {names[0]} is not null', f'where {names[0]}::varchar <> \'0\''])
        lim, off = C([1, 3, 10, 10, 64, 65, 1000]), C([0, 0, 0, 5, 1000])
        body = f"from read_parquet({src}) {where} group by {', '.join(names)}"; shown = names + extra
        rows = [norm(r) for r in db.execute(f"select {', '.join(shown + [by])} {body}").fetchall()]; groups = set(rows)
        want = [norm(r)[0] for r in db.execute(f"select {by} x {body} order by x desc nulls last limit {lim} offset {off}").fetchall()]
        q = f"select {', '.join(shown + [by + ' x'])} {body} order by x desc nulls last limit {lim} offset {off}"
        floats = [i for i, x in enumerate(shown) if x.startswith('avg')]
        whole = f"select count(*), sum(x * x), sum(x * (hi % 1009)), sum(lo % 997) from (select {', '.join(names)}, count(*) x, max(u) hi, min(u) lo {body})"; all = norm(db.execute(whole).fetchone())
        for w in C([(1, 4), (2, 16), (1, 2)]):
            tried += 1
            p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(w), '--cache-memory', C(['0', '500']), q], capture_output=True, text=True, timeout=120)
            got = [told(['NULL' if v == '' else v for v in r], floats) for r in [*csv.reader(io.StringIO(p.stdout))][1:]]
            # Of all groups, those that aren't shown too.
            t = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(w), whole], capture_output=True, text=True, timeout=120); told_all = tuple(t.stdout.strip().split('\n')[-1].split(','))
            if told_all != all: bad += 1; print('BAD seed', s, 'workers', w, 'rows', n, whole, *keys, again, told_all, all, t.stderr[-300:], sep='\n  ')
            if p.returncode or [r[-1] for r in got] != want or len(set(got)) < len(got) or not groups.issuperset(got):
                bad += 1
                if bad < 4: print('BAD seed', s, 'workers', w, 'rows', n, q, *keys, 'got', len(got), got[:3], 'want', want[:3], 'not groups', [r for r in got if r not in groups][:3], p.stderr[-300:], sep='\n  ')
        for f in range(files): os.unlink(f'{d}/{f}.parquet')
print('bad', bad, 'of', tried)
sys.exit(bool(bad))
