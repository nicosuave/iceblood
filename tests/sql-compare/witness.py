# Differential test against DuckDB of joins that only ask whether a match exists: EXISTS, NOT EXISTS, IN, NOT IN, ANY, ALL, SEMI,
# ANTI and LEFT JOIN .. IS NULL, as filters and as values, under conditions beside the equality or without one.
# BIN SEED N. Keys have from one to thousands of rows, columns few or many distinct values and nulls, and either side is
# empty at times, so that rounds, shortlists and marks of the build side all run.
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, tempfile
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect(); tmp = tempfile.TemporaryDirectory(); files = []
def table(n):
    """A key `g`, a number `i`, and `v` and `w` of some type with few or many values, as SQL that both read alike."""
    null = lambda x: C([x, x, f'case when i % {C([2, 7, 50])} = 1 then null else {x} end'])
    few, many = C([1, 2, 3, 5]), C([100, 5000])
    # With `i` nearly all values are different, so that texts aren't looked up as they are kept.
    of = lambda k: C(['i', f'(i * {R.randrange(1, 999, 2)}) % {k}', f'(i // 7) % {k}', f'g0 % {k}', f'case when i % 1999 = 5 then 99 else g0 % {k} end'])
    keys = C([1, 1, 3, 40, 1000, 100000])
    return null(f'g0'), null(f'({of(C([few, few, many]))})'), null(f'({of(C([few, many]))})'), f"(select i, {C([f'(i * {R.randrange(1, 99, 2)}) % {keys}'] * 3 + ['case when i % 3 = 0 then i % 200 else i end'])} g0 from range({n}) t(i))"
def differing():
    """Whether a row's key has another text, where nearly all texts are different: scans stop looking those up, and an answer needs them."""
    path = f'{tmp.name}/{len(files)}.parquet'; files.append(path)
    c.execute(f"copy (select i, case when i % 3 = 0 then i % {C([5, 200, 3000])} else i end g, {C(["'v' || i", "'v' || i // 2", "case when i % 9 = 1 then null else 'v' || i end"])} v from range({C([3000, 6000, 20000])}) t(i)) to '{path}'")
    return f"select count(*), sum(x.i) from '{path}' x where {C(['', 'not '])}exists (select 1 from '{path}' y where y.g = x.g and y.v <> x.v and y.i >= {C([0, 0, 500, 2500])}) and x.i < {C([50, 4000, 30000])}"
def paired():
    """Joins that test `<>` for each pair of such texts, whose build side keeps them as they came. What reads them afterwards may need one number for equal ones."""
    path = differing().split("'")[1]
    of = C(['x.g = y.g and x.v <> y.v', 'x.i = y.i + 1 and x.v <> y.v', 'x.i = y.i + 1 and (x.v <> y.v or x.g = 3)', "x.i = y.i + 1 and x.v <> y.v and y.v <> 'v7'", 'x.i = y.i and not (x.v <> y.v)'])
    want = C(['count(*), sum(x.i), sum(y.i)', 'count(distinct y.v), count(distinct x.v)', 'max(y.v), min(x.v), count(y.v)', 'count(*), count(*) filter (x.v <> y.v), count(*) filter (x.v = y.v)'])
    if R.random() < .3: return f"select count(*), sum(n), max(v) from (select y.v, count(*) n from '{path}' x join '{path}' y on {of} where x.i < 4000 group by y.v)"
    if R.random() < .3: return f"select count(*), sum(x.i) from '{path}' x join '{path}' y on {of} join '{path}' z on z.v = y.v where x.i < 2000 and z.v <> x.v"
    return f"select {want} from '{path}' x {C(['', 'left '])}join '{path}' y on {of} where x.i < {C([50, 4000])}"
def gen():
    if R.random() < 0.08: return differing()
    if R.random() < 0.08: return paired()
    kind = C(['num', 'num', 'text', 'text', 'real', 'dec', 'date', 'big', 'mixed'])
    f = {'num': lambda x: x, 'mixed': lambda x: x, 'text': lambda x: f"'v' || ({x})", 'dec': lambda x: f'({x})::decimal(12, 2)', 'date': lambda x: f"date '2020-01-01' + ({x})::int",
         'real': lambda x: f"case {x} when 1 then 'nan'::double when 2 then -0.0::double when 0 then 0.0::double else ({x})::double / 4 end",
         'big': lambda x: f"({x})::hugeint * 100000000000000000000"}[kind]
    def side(n, other):
        g, v, w, src = table(n)
        t = '::double' if other and kind == 'mixed' else ''
        q = f'(select i, {g} g, ({f(v)}){t} v, ({f(w)}) w from {src})'
        if R.random() < 0.6: return q
        # Scans keep texts in another way.
        files.append(f'{tmp.name}/{len(files)}.parquet')
        c.execute(f"copy {q} to '{files[-1]}'")
        return f"(from '{files[-1]}')"
    x, y = side(C([0, 1, 50, 700, 5000, 9000, 20000]), False), side(C([0, 1, 40, 700, 5000, 9000, 20000]), True)
    op = lambda: C(['<>', '<>', '<>', '<', '<=', '>', '>='])
    cond = lambda: C([lambda: f'y.v {op()} x.v', lambda: f'x.v {op()} y.v', lambda: f'y.w {op()} x.w', lambda: 'y.v is distinct from x.v', lambda: f'(y.v {op()} x.v or y.w {op()} x.w)', lambda: f'y.i {op()} x.i',
                      lambda: 'y.i % 3 <> x.i % 5', lambda: f'x.i % {C([2, 9])} = 1', lambda: 'coalesce(y.v <> x.v, y.i % 2 = 0)', lambda: 'not (y.v = x.v)', lambda: 'y.v between x.v and x.w'])()
    conds = [cond() for _ in range(C([1, 1, 1, 2, 2, 3]))]
    if C([0, 1, 1, 1]): conds.append('y.g = x.g')
    R.shuffle(conds); on = ' and '.join(conds)
    sub = lambda col: f'(select {col} from {y} y where {on})'
    how = C(['exists', 'exists', 'not exists', 'not exists', 'in', 'not in', 'any', 'all', 'semi', 'anti', 'left', 'left', 'or', 'value', 'two', 'left more'])
    sums = 'count(*), sum(x.i), min(x.i)'
    if how in ('exists', 'not exists'): return f'select {sums} from {x} x where {how} {sub("1")}'
    if how in ('in', 'not in'): return f'select {sums} from {x} x where x.v {how} {sub("y.v")}'
    if how in ('any', 'all'): return f'select {sums} from {x} x where x.v {C(["<", ">=", "<>"])} {how} {sub("y.v")}'
    if how in ('semi', 'anti'): return f'select {sums} from {x} x {how} join {y} y on {on}'
    if how == 'left': return f'select {sums}, count(y.i), max(y.w) from {x} x left join {y} y on {on} where y.{C("gviw")} is null'
    if how == 'left more': return f'select {sums}, count(y.i), sum(z.i) from {x} x left join {y} y on {on} left join {side(40, True)} z on z.g = x.g and z.i is distinct from y.i where y.{C("gv")} is null and (y.i is null or x.i > 5)'
    if how == 'or': return f'select {sums} from {x} x where x.i % 7 = 0 or {C(["", "not "])}exists {sub("1")}'
    if how == 'two': return f'select {sums} from {x} x where exists {sub("1")} and not exists (select 1 from {side(300, True)} y where y.g = x.g and {cond()})'
    return f'select x.i, {C(["", "not "])}exists {sub("1")}, x.v in {sub("y.v")} from {x} x where x.i < 500 order by 1'
def norm(v):
    if v is None or v == 'NULL': return 'NULL'
    if isinstance(v, bool): return str(v).lower()
    try: return '%.9g' % float(v)
    except (ValueError, TypeError): return str(v)
ok = bad = refused = rows = late = 0
c.execute('set threads=4')
for i in range(N):
    q = gen(); opts = C([[], [], [], ['--workers', '1'], ['--memory', '1'], ['--without', 'range-joins'], ['--without', 'range-joins']])
    try: want = [[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e:
        refused += 1
        if refused < 3: print(str(e)[:300], q)
        continue
    try: r = subprocess.run([B, *opts, q], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired: late += 1; print('LATE', opts, q, flush=True); continue
    got = [[norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
    # Nested loops of thousands of rows on either side.
    if '--memory' in opts and 'out of memory' in r.stderr: refused += 1; continue
    if r.returncode or got != want: bad += 1; print('BAD', opts, q, r.stderr[-300:], [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], flush=True)
    else: ok += 1
    rows += len(want) > 0 and want[0][0] not in ('0', 'NULL')
print(seed, 'ok', ok, 'bad', bad, 'late', late, 'refused', refused, 'with matches', rows)
sys.exit(bool(bad + late))
