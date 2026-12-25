# few_rows.py BIN SEED N: random joins of a table with one of a few rows on conditions other than equalities (LIKE, ILIKE,
# contains, regexp_matches, ranges, OR, computed ones), and plain filters of many LIKEs, checked against DuckDB with and
# without `--without few-rows`. Texts have wildcards, special characters of regular expressions, nulls and letters outside
# ASCII, and rows match several patterns. For pkg/engine/few_rows.blood. Needs duckdb.
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-few-rows-')
C = duckdb.connect()
WORDS = ['ab', 'Ab', 'b', 'c.d', 'a+b', '(x', 'x)', '[q]', '100%', 'a_b', '\\', '\\d', '^a', 'a$', 'a|b', '*', '?', '{2}', 'é', 'É', 'ß', '日本', ' ', "it's", '-', '#1', 'zz top', '\n', '"', ',']
text = lambda: ''.join(R.choice(WORDS) for _ in range(R.randrange(0, 6)))
sql = lambda s: 'null' if s is None else "'" + s.replace("'", "''") + "'"
C.execute('create table t (id bigint, k bigint, s varchar, r varchar, d date)')
C.executemany('insert into t values (?, ?, ?, ?, date \'2024-01-01\' + ?::int)', [(i, R.randrange(50), R.choice([None, *[text()] * 9]), R.choice([None, text(), text()]), R.randrange(400)) for i in range(3000)])
C.execute(f"copy (select * from t) to '{T}/t.parquet' (row_group_size 2048)")
C.execute(f"copy (select range k, 'n' || range % 7 n from range(40)) to '{T}/u.parquet'")
os.mkdir(T + '/none')


def small(n):
    """The few rows, or a query over them."""
    v = rows_of(n)
    if R.random() < .6: return v
    return R.choice(['(select distinct * from {})', '(select min(i) i, p, max(a) a, max(b) b from {} group by p)', '(select * from {} where b < 25)', '(select * from {} where i in (select id from t where k < 30))',
        '(select i, p, a, b from {} union all select i + 100, upper(p), a, b from {} where i < 3)', '(select * from {} order by i limit 7)', "(select v.i, v.p || coalesce(u.n, '') p, v.a, v.b from {} left join u on v.b = u.k + 20)",
        '(select i, lag(p) over (order by i) p, a, b from {})', '(select i, unnest([p, lower(p), null]) p, a, b from {})']).replace('{}', v) + ' v'


def rows_of(n):
    # Without the first two each row has a text to look for, so that all are looked for in one pass.
    odd = R.choice([[None, ''], [None], []])
    rows = [(i, R.choice([*odd, text() or 'b', R.choice(WORDS), R.choice(WORDS), R.choice(WORDS), R.choice(WORDS)]), R.randrange(-5, 400), R.randrange(50)) for i in range(n)]
    values = '(values ' + ', '.join(f"({i}::bigint, {sql(s)}::varchar, {a}::bigint, {b}::bigint)" for i, s, a, b in rows or [(-1, None, 0, 0)]) + ') v(i, p, a, b)'
    if n and R.random() < .7: return values
    f = f'{T}/v{R.randrange(10**9)}.parquet'
    C.execute(f"copy (select * from {values}{'' if n else ' where false'}) to '{f}'")
    return f"'{f}' v"


def condition():
    x = R.choice(['t.s', 't.s', 'lower(t.s)', "coalesce(t.s, 'ab')", 't.r', 't.s || t.r'])
    if R.random() < .3: return R.choice(["{} like '%' || v.p || '%'", "contains({}, v.p)", "{} like v.p || '_%'"]).format(x)
    return R.choice([
        lambda: f"{x} like '%' || v.p || '%'",
        lambda: f"{x} like '%' || v.p || '%'",
        lambda: f"{x} like '%' || lower(v.p) || '%'",
        lambda: f"{x} ilike '%' || v.p || '%'",
        lambda: f"{x} like v.p || '%'",
        lambda: f"{x} like '%' || v.p",
        lambda: f"{x} like '%' || v.p || '%' escape '#'",
        lambda: f"{x} not like '%' || v.p || '%'",
        lambda: f"contains({x}, v.p)",
        lambda: f"starts_with({x}, v.p)",
        lambda: f"regexp_matches({x}, regexp_escape(v.p))",
        lambda: f"(t.k = v.b or {x} like '%' || v.p || '%')",
        lambda: "(t.k = v.b or t.id = v.a)",
        lambda: "t.k between v.b and v.b + 3",
        lambda: "t.k % 7 = v.b % 7",
        lambda: "abs(t.k - v.b) < 2",
        lambda: "t.k <> v.b",
        lambda: "date_diff('day', date '2024-01-01', t.d) < v.a",
        lambda: "(t.s is null) = (v.p is null)",
        lambda: f"length({x}) = length(v.p)",
        lambda: "v.a / t.k > 3",
    ])()


def likes():
    x = R.choice(['t.s', 'lower(t.s)', 't.r'])
    one = lambda: R.choice(['{} like {}', '{} like {}', '{} like {}', 'contains({}, {})', '{} ilike {}']).format(x, sql(R.choice(['%{}%', '%{}%', '%{}%', '{}%', '%{}']).format(text() if R.random() < .3 else R.choice(WORDS))))
    e = ' or '.join(one() for _ in range(R.randrange(2, 9)))
    return R.choice([f'({e})', f'not ({e})', f'({e}) is null', f'({e} or t.k = 3)'])


def query():
    if R.random() < .3: return f"select t.id, t.s from t where {likes()}"
    n = R.choice([0, 1, 2, 3, 5, 12, 23, 40, 64, 65, 90])
    on = ' and '.join(condition() for _ in range(R.choice([1, 1, 1, 2, 3])))
    more = R.choice(['', f' where t.k < {R.randrange(50)}', f' where {likes()}'])
    if R.random() < .4: return f"select t.id, u.n, v.i, v.p from t join u on t.k = u.k join {small(n)} on {on}{more}"
    if R.random() < .2: return f"select t.id, count(v.i), max(v.p) from t left join {small(n)} on {on}{more} group by 1"
    if R.random() < .2: return f"select t.id from t{more or ' where true'} and {R.choice(['', 'not '])}exists (select 1 from {small(n)} where {on})"
    return f"select {R.choice(['t.id, v.i', 't.id, t.s, v.i, v.p', 'count(*), sum(t.id)'])} from t join {small(n)} on {on}{more}"


files = lambda q: q.replace('from t', f"from '{T}/t.parquet' t").replace('join u ', f"join '{T}/u.parquet' u ")
bad, filtered, together = 0, 0, 0
try:
    for i in range(N):
        q = files(query())
        try: want = C.execute(q).fetchall()
        # DuckDB 2.0.1 fails to bind some filters on `x is null` beside a LIKE.
        except duckdb.InternalException: continue
        except duckdb.Error as e: want = None
        steps = subprocess.run([BIN, '--folder', T + '/none', '--stats', q], capture_output=True, text=True, errors='replace', timeout=120).stderr
        filtered += 'filtered by' in steps
        together += 'in one pass' in steps
        count = lambda rows: collections.Counter(rows)
        for more in [], ['--without', 'few-rows']:
            out = f'{T}/out.parquet'
            r = subprocess.run([BIN, '--folder', T + '/none', *more, f"copy ({q}) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
            got = C.execute(f"select * from '{out}'").fetchall() if r.returncode == 0 else None
            if (got is None) != (want is None) or got is not None and count(got) != count(want):
                bad += 1
                print('DIFFERENT', more, r.stderr[-300:] if got is None else (len(got), None if want is None else len(want)), '\n', q)
            if os.path.exists(out): os.remove(out)
finally:
    shutil.rmtree(T)
print(f'{N} queries, {filtered} with a filter from the small side, {together} with one pass for all texts, {bad} bad')
sys.exit(bad > 0)
