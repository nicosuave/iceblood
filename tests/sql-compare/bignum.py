# bignum.py BIN SEED N [-v]: random queries on BIGNUM against DuckDB: arithmetic, comparisons, IN, joins, groupings, set operations, windows and
# casts, over values around the ends of the integer types, 10^38 and up to 2^2040. Needs duckdb.
# Not compared: casts that only iceblood has (docs/sql.md) and more than 12 digits of a DOUBLE, whose last one DuckDB doesn't always round.
import collections, os, random, sys
import duckdb
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'oracles'))
import engines

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice
SIZES = [0, 1, 2, 10, 2**8, 2**31, 2**63, 2**64, 2**127, 2**128, 10**38, 10**39, 2**200, 10**300, 2**2040]
TYPES = ['bigint', 'hugeint', 'ubigint', 'integer', 'varchar', 'uhugeint', 'tinyint']
AGGS = ['lag', 'lead', 'first_value', 'max', 'min']


def number():
    if R.random() < .6: return C([-1, 1]) * C(SIZES) + C([0, 0, 1, -1])
    most = 10**C([1, 3, 20, 40, 80])
    return R.randrange(-most, most)


def rows(n):
    def value(): return 'null' if R.random() < .12 else f"'{number()}'"
    made = ', '.join(f'({i}, {value()}, {value()}, {R.randrange(4)})' for i in range(max(n, 1)))
    return f"(select i, a::bignum a, b::bignum b, g from (values {made}) q(i, a, b, g){'' if n else ' where i < 0'})"


def value(depth=0):
    r = R.random()
    if depth > 1 or r < .4: return C(['a', 'b'])
    if r < .5: return f"'{number()}'::bignum"
    x, y = value(depth + 1), value(depth + 1)
    return f'({x} {C("+-")} {y})' if r < .75 else f'(-{x})' if r < .85 else f"{C(['coalesce', 'greatest', 'least'])}({x}, {y})"


def condition():
    r = R.random()
    if r < .6: return f"{value()} {C(['=', '<', '>', '<=', '>=', '<>', 'is distinct from'])} {value()}"
    return f'{value()} between {value()} and {value()}' if r < .8 else f"{value()} in ({value()}, {value()}, '{number()}'::bignum)"


def query():
    t, u = f'{rows(C([0, 1, 5, 30, 30]))} t', f'{rows(9)} u'
    return C([
        lambda: f'select i, ({value()})::varchar from {t} where {condition()} order by i',
        lambda: f"select ({value()})::varchar, i from {t} order by {value()} {C(['asc', 'desc'])} nulls {C(['first', 'last'])}, i limit {C([3, 10, 100])}",
        lambda: f'select g, min(a)::varchar, max(b)::varchar, count(distinct a) from {t} group by g order by g',
        lambda: f'select a::varchar, count(*), min(i) from {t} group by a order by 3',
        lambda: f"select t.i, u.i from {t} {C(['', 'left', 'full'])} join {u} on t.a = u.{C('ab')} order by all",
        lambda: f"select i from {t} where a {C(['', 'not '])}in (select b from {u} {C(['', 'where b is not null'])}) order by i",
        lambda: f"select x::varchar from (select a x from {t} {C(['union', 'intersect', 'except', 'union all'])} select b from {u}) order by x",
        lambda: f'select i, ({C(AGGS)}(a) over (partition by g order by i))::varchar, rank() over (order by b) from {t} order by i',
        lambda: f"select i, try_cast(a as {C(TYPES)})::varchar, try_cast(b as double) from {t} order by i",
    ])()


def told(rows): return [tuple(float('%.12g' % v) if isinstance(v, float) else v for v in r) for r in rows]


S = engines.Session('bignum', BIN, [], [])
seen = collections.Counter()
for _ in range(N):
    q = query()
    try: want = told(duckdb.execute(q).fetchall())
    except duckdb.Error as e: want = str(e)
    try: got = told(S.rows(q))
    except (engines.Refused, engines.Broken) as e: got = str(e)
    refused = isinstance(want, str)
    how = 'both refuse' if refused and isinstance(got, str) else 'only DuckDB refuses' if refused else 'same' if want == got else 'WRONG'
    seen[how] += 1
    if how == 'WRONG' or how == 'only DuckDB refuses' and '-v' in sys.argv: print(f'--- {how}\n{q[:3000]}\n  DuckDB   {str(want)[:600]}\n  iceblood {str(got)[:600]}')
S.close()
print(seed, dict(seen))
sys.exit(1 if seen['WRONG'] else 0)
