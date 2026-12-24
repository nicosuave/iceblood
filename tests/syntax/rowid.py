"""Randomized rowid differential test against DuckDB: SELECT, DELETE, UPDATE and MERGE over a multi-file table.

usage: rowid.py ICEBLOOD [SEED N] [-v]
t has one data file per INSERT (1 to 300,000 rows) with position deletes; u holds 40 join keys. Most filters prune files by min/max
bounds, which must not shift the rowids of the remaining files. The setup never deletes all rows of a file, because dropping the file renumbers later ones.
UPDATE preserves rowid in DuckDB but not in iceblood, so each DML statement runs in a transaction that is rolled back, and only the table contents are compared."""
import csv, io, random, shutil, subprocess, sys, tempfile
import duckdb

args = [a for a in sys.argv[1:] if a != '-v']
BIN = args[0]
seed, N = (int(args[1]), int(args[2])) if len(args) > 2 else (1, 300)
R = random.Random(seed)
D = tempfile.mkdtemp().replace('\\', '/')
C = duckdb.connect()

def run(q, folder=f'{D}/lake'):
    p = subprocess.run([BIN, '--folder', folder, q], capture_output=True, text=True, encoding='utf-8')
    return p.returncode, p.stdout, p.stderr.strip()

SETUP = ['create table t(i bigint, g integer, s varchar)', 'create table u(k bigint, name varchar)', "insert into u select n * 37 % 400, 'n' || n from range(40) r(n)"]
at = 0
for n in [5, 1, 40, 300000, 200, 3]:
    SETUP.append(f"insert into t select n + {at}, (n * 7) % 5, 's' || (n * 13) % 11 from range({n}) r(n)")
    at += n
SETUP += ['delete from t where i % 10 = 3', 'delete from t where i in (0, 6, 47)', "insert into t values (-1, 9, 'late')"]
for q in SETUP:
    C.execute(q)
    code, _, err = run(q)
    if code: sys.exit(f'{q}\n{err}')
TOP = at + 1

def number(): return R.choice([R.randrange(50), R.randrange(TOP), TOP - R.randrange(210), 5, 6, 46, 300046])

def test(p='', plain=False):
    """A random predicate; `plain` excludes subqueries, which join conditions don't support."""
    while plain:
        t = test(p)
        if 'select' not in t: return t
    r = f'{p}rowid'
    a, b = sorted([number(), number()])
    return R.choice([lambda: f'{r} = {a}', lambda: f'{r} < {a}', lambda: f'{r} >= {a}', lambda: f'{r} between {a} and {b}', lambda: f'{r} in ({a}, {b}, {number()})', lambda: f'{r} not in ({a}, {b})',
                     lambda: f'{r} % {R.randrange(2, 9)} = 1', lambda: f'{r} = {p}i', lambda: f'{r} <> {p}i', lambda: f'{p}i > {a}', lambda: f'{p}i between {a} and {b}', lambda: f'{p}g = {R.randrange(6)}', lambda: f'{r} is not null',
                     lambda: f'{r} in (select k from u)', lambda: f'{r} < (select max(k) from u)', lambda: f'({r} < {a} or {p}i = {b})', lambda: f"{p}s = 's{R.randrange(12)}'"])()

def query():
    w = f'{test()} and {test()}' if R.random() < 0.5 else test()
    j = f'{test("t.", True)} and {test("t.", True)}'
    return R.choice([
        lambda: f'select count(*), sum(rowid), min(rowid), max(rowid), sum(i) from t where {w}',
        lambda: f'select rowid, * from t where {w} order by rowid{R.choice(["", " desc"])} limit {R.randrange(1, 30)}',
        lambda: f'select rowid from t where {w} order by i, rowid limit 9',
        lambda: f'select rowid, i from t where {w} order by g, rowid desc limit 9 offset {R.randrange(20)}',
        lambda: f'select g, count(*), min(rowid), max(rowid) from t where {w} group by g order by g',
        lambda: f'select t.rowid, u.rowid, i, name from t join u on t.rowid = u.k where {j} order by all',
        lambda: f'select u.rowid, name, i from u left join t on t.rowid = u.k and {j} order by all',
        lambda: f'select count(*), sum(a.i - b.i) from t a join t b on a.rowid = b.rowid where {test("a.")}',
        lambda: f'select count(*) from t a join t b on a.rowid + 1 = b.rowid where {test("b.")}',
        lambda: f'select count(*), sum(rowid) from t where rowid not in (select min(rowid) from t group by g, s) and {w}',
        lambda: f'select rowid, i, row_number() over (order by rowid desc) as n from t where {w} qualify n <= 5 order by n',
        lambda: f'select rowid, g, i from t where {w} qualify row_number() over (partition by g order by rowid) = 1 order by g',
        lambda: f'select count(distinct rowid), count(rowid) from t where {w}',
        lambda: f'select distinct on (g) g, rowid from t where {w} order by g, rowid',
        lambda: f'select k, (select i from t where t.rowid = u.k) as i from u order by k, i',
        lambda: f'select count(*) from u where exists (select 1 from t where t.rowid = u.k and {test("t.")})',
        lambda: f'with a as (select rowid as r, * from t where {w}), b as (select rowid as r, * from t) select count(*), sum(a.r - b.r) from a join b using (i)',
        lambda: f'select sum(r) from (select rowid as r from t where {w} union all select rowid from u)',
        lambda: f'select arg_min(i, rowid), arg_max(s, rowid), first(i order by rowid) from t where {w}',
        lambda: f'select ROWID + 1 as r, T.RowId from t where {w} order by 1 limit 5',
    ])()

def change(t):
    w = test()
    return R.choice([
        lambda: f'delete from {t} where {w}', lambda: f'delete from {t} where rowid not in (select min(rowid) from {t} group by g, s)', lambda: f'delete from {t} where rowid in (select max(rowid) from {t} group by i % 7)',
        lambda: f'update {t} set i = rowid where {w}', lambda: f'update {t} set g = g + 1 where {w}', lambda: f'delete from {t} using u where {t}.rowid = u.k',
        lambda: f'merge into {t} using u on {t}.rowid = u.k when matched and u.k % 2 = 0 then delete when matched then update set s = name',
    ])()

def text(v):
    if v is None: return 'NULL'
    return str(v)

def split(out, n):
    """Splits the output of `n` queries at the marker query that precedes each."""
    parts, now = [], None
    for r in csv.reader(io.StringIO(out)):
        if r == ['next query']: now = []; parts.append(now)
        elif now is not None: now.append(r)
    return [p[1:-1] if k + 1 < n else p[1:] for k, p in enumerate(parts)]

bad = 0
queries = [query() for _ in range(N)]
for at in range(0, N, 25):
    some = queries[at:at + 25]
    code, out, err = run('; '.join(f"select 'next query' as mark; {q}" for q in some))
    got = split(out, len(some))
    for k, q in enumerate(some):
        want = [[text(v) for v in r] for r in C.execute(q).fetchall()]
        if k < len(got) and got[k] == want: continue
        bad += 1
        print('DIFFERENT', q, '\n   duckdb', str(want)[:300], '\n   ours  ', str(got[k])[:300] if k < len(got) else err[:300])
        if k >= len(got): break
for k in range(max(N // 15, 1)):
    q = change('t')
    C.execute('begin')
    C.execute(q)
    want = C.execute("select count(*), sum(i), sum(g), string_agg(distinct s, ' ' order by s) from t").fetchall()
    C.execute('rollback')
    code, out, err = run(f"begin; {q}; select 'next query' as mark; select count(*), sum(i), sum(g), string_agg(distinct s, ' ' order by s) from t; rollback")
    got = split(out, 1)
    if code or not got or got[0][:1] != [[text(v) for v in want[0]]]:
        bad += 1
        print('DIFFERENT', q, '\n   duckdb', want, '\n   ours  ', got, err[:300])
    elif '-v' in sys.argv: print(q, '=>', want)
shutil.rmtree(D)
print(f'rowid {N} bad {bad}')
sys.exit(bad > 0)
