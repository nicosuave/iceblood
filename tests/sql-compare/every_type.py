"""Every operator over the smallest and largest value of each type, as DuckDB's test_all_types() has them, in a CTE, a Parquet file and
a table, against DuckDB: python3 tests/sql-compare/every_type.py BIN"""
import os, sys, tempfile
os.environ['ICEBLOOD_BINARY'] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../python/src'))
import iceblood
from type_values import C, c

def text_of(con):
    names = [r[0] for r in con.execute('describe from test_all_types()').fetchall()]
    return names, con.execute('select ' + ', '.join(f'"{n}"::varchar' for n in names) + ' from test_all_types()').fetchall()

QUERIES = [
    'min(x)::varchar, max(x)::varchar, count(distinct x), count(x) from t',
    'x::varchar, count(*), min(n), max(n) from t group by x order by 1 nulls last',
    'list(x order by n)::varchar from t',
    'n, x::varchar from t order by x, n',
    'n, x::varchar from t order by x desc nulls first, n',
    'n from t order by x nulls first, n limit 4',
    'count(*), sum(a.n*100+b.n) from t a join t b on a.x=b.x',
    'count(*) from t a join t b on a.x is not distinct from b.x',
    'count(*), sum(a.n) from t a join t b on a.x<b.x',
    'count(*) from t a where x in (select x from t where n<2)',
    'count(*) from t where x not in (select x from t where n=1)',
    'count(*) from t where x >= (select min(x) from t)',
    'n, lag(x) over (order by n)::varchar, first_value(x) over (partition by x order by n)::varchar, rank() over (order by x), max(x) over (order by n rows 2 preceding)::varchar from t order by n',
    'n, coalesce(x,(select max(x) from t))::varchar, least(x,(select max(x) from t))::varchar, greatest(x,(select min(x) from t))::varchar from t order by n',
    'arg_min(n,x), arg_max(n,x), arg_min(x,n)::varchar, arg_max(x,n)::varchar, mode(x)::varchar from t',
    'n, x::varchar::TYP is not distinct from x from t order by n',
    'n, x::json::varchar from t order by n',
    'n, to_json(x)::varchar from t order by n',
    'n, x::variant::varchar from t order by n',
    'n, x::variant::TYP is not distinct from x from t order by n',
    'distinct x::varchar from t order by 1',
    'x::varchar from (select x from t union select x from t) order by 1',
    'x::varchar from (select x from t except select x from t where n<4) order by 1',
    'count(*) from (select x from t intersect all select x from t where n>4)',
    "{'a':x}::varchar, [x,x]::varchar, row(x)::varchar, {'a':x}={'a':x}, [x] < [x,x] from t order by n",
    "min({'a':x})::varchar, max([x])::varchar, count(distinct [x]) from t",
    'list_distinct(list(x)).len(), list_sort(list(x))::varchar, list_contains(list(x), min(x)), list_position(list(x order by n), max(x)) from t',
    'typeof(x) from t limit 1',
    'n, x is null, x = x, x <> x, x < x, x between x and x, nullif(x,x)::varchar from t order by n',
    'min(x,2)::varchar, max(x,2)::varchar from t',
    'any_value(x)::varchar, first(x)::varchar, last(x)::varchar from t where n<4',
    "string_agg(x::varchar, ';' order by n) from t",
    'n, struct_pack(x:=x).x::varchar, map([n],[x])::varchar, map([n],[x])[n]::varchar from t order by n',
    'x::varchar, count(*), grouping(x) from t group by rollup(x) order by 1,2,3',
    'n,x::varchar from (select *, row_number() over (partition by x order by n) r from t) where r=1 order by n',
    'count(*) from t a semi join t b on a.x=b.x and a.n<>b.n',
    'count(*), sum(b.n) from t a left join t b on a.x=b.x and b.n<3',
    "length(x::varchar), x::varchar like '%a%' from t order by n",
    'quantile_disc(x,0.5)::varchar, median(x)::varchar from t',
    'count(*) from (summarize select x from t)',
    'min::varchar,max::varchar,count,null_percentage::varchar from (summarize select x from t)',
    'histogram(x)::varchar from t',
    'count(*), count(b.n) from t a asof join t b on a.x >= b.x',
    'n, x in (select x from t where n = 0), x not in (select x from t where n = 1) from t order by n',
    'hash(x) = hash(x) from t',
]
# What differs on purpose: a type by its name, or the start of a query and the types.
KNOWN = {
    'typeof': {'timestamp_s', 'timestamp_ms', 'geometry', 'union'} | {n for n, t, _, _ in C if '3]' in t},
    'n, x::variant::varchar': {'geometry'},  # VARIANT has no geometries in Parquet, so they are their bytes
    'n, x::variant::TYP': {'hugeint'},       # nor numbers of over 38 digits
    'hash(x)': {'geometry'},
    'count(*), count(b.n) from t a asof': {'union'},
}
folder = tempfile.mkdtemp()
ours = iceblood.connect(folder=folder + '/tables', init=False)
asked = bad = 0
def answer(con, q):
    try: return [str(r) for r in con.execute(q).fetchall()]
    except Exception as e: return '!! ' + str(e)[:200]

for name, typ, low, high in C:
    rows = f'select q::int n, case i when 0 then cast({low} as {typ}) when 1 then cast({high} as {typ}) end x from (select q, (q * 2) % 3 i from range(7) p(q))'
    for form in ('cte', 'parquet', 'table'):
        if form != 'cte' and name == 'hugeint' or form == 'parquet' and name == 'union': continue  # over 38 digits are refused; a struct to DuckDB
        place = {'cte': 'src', 'parquet': f"'{folder}/{name}.parquet'", 'table': f'"k_{name}"'}[form]
        if form == 'parquet': made = [answer(ours, f'copy ({rows}) to {place}')]
        else: made = [answer(k, f'create table {place} as {rows}') for k in (c, ours)] if form == 'table' else []
        for m in made:
            if isinstance(m, str): bad += 1; print('WRONG', form, name, m)
        for q in QUERIES:
            if any(q.startswith(k) and name in v for k, v in KNOWN.items()): continue
            text = 'select ' + q.replace('TYP', typ).replace(' from t', f' from {place}').replace('join t ', f'join {place} ')
            if form == 'cte': text = f'with src as materialized ({rows}) {text}'
            want, got = answer(c, text), answer(ours, text)
            asked += 1
            if isinstance(want, str) or want == got: continue
            bad += 1
            print('WRONG', form, name, '|', q, '\n  duck', str(want)[:200], '\n  ours', str(got)[:200])
            if isinstance(got, str) and ('ended' in got or 'closed' in got): ours = iceblood.connect(folder=folder + '/tables', init=False)
asked += 1
if text_of(c) != text_of(ours): bad += 1; print('WRONG test_all_types()')
print(f'{asked} queries, {bad} wrong')
sys.exit(bad > 0)
