# lambda_syntax.py BIN: `SET lambda_syntax` and lambdas written `x -> body`, against DuckDB in each mode of the setting.
import csv,io,subprocess,sys,duckdb
B=sys.argv[1]
ON="set lambda_syntax='ENABLE_SINGLE_ARROW'; "
MODES=['',"set lambda_syntax='DEFAULT'; ","set lambda_syntax='DISABLE_SINGLE_ARROW'; ",ON]
T="(values (1, [1, 2, 3], '{\"a\": [5, 6]}'::json), (2, [4], '{\"a\": 1}'::json), (3, null, null)) t(k, l, j)"
# In every mode: what an arrow lambda gives with ENABLE_SINGLE_ARROW fails in the others.
QUERIES=[
 "select list_transform([1, 2], x -> x + 1)","select list_transform([1, 2], (x, i) -> x + i)","select list_transform([1, 2], (x -> x + 1))","select list_transform([1, 2], ((x)) -> x)","select list_transform([1, 2], row(x) -> x)",
 "select list_transform([1, 2], X -> x)",'select list_transform([1, 2], "a b" -> "a b" * 2)',"select array_transform([1], x -> x)","select list_apply([1], x -> x)","select array_apply([1], x -> x)","select apply([1], x -> x)",
 "select list_filter([1, 2, 3], x -> x > 1 and x < 3)","select list_filter([1, 2, 3], x -> x = 1 or true)","select filter([1, 2, 3], x -> x in (1, 2))","select array_filter([1, 2, 3], x -> x between 2 and 3)","select list_filter(['a', 'b'], s -> s like 'a%')",
 "select list_transform([1, null], x -> x is not null)","select list_transform([1, 2], x -> not (x > 1))","select list_filter([1, 2, 3], x -> not x = 1 and x < 3)","select list_transform([1, 2], x -> -x)","select list_transform([1, 2], x -> x is distinct from 1)","select list_transform([1, 2], x -> x::varchar || 'a')","select list_transform([1, 2], x -> case when x = 1 then 'a' else 'b' end)",
 "select list_transform([1], x -> {'a': x})","select list_transform([3], x -> [x])","select list_transform([{'a': 1}], x -> x.a)","select list_reduce([1, 2, 3], (a, b) -> a + b)","select list_reduce([1, 2, 3], (a, b) -> a + b, 10)","select array_reduce([1, 2, 3], (a, b, i) -> a + b * i)","select reduce([1, 2], (a, b) -> a * b)",
 "select [1, 2].list_transform(x -> x + 1)","select [1, 2].list_filter(x -> x > 1).list_transform(x -> x * 3)","select main.list_transform([1], x -> x)",'select "list_transform"([1], x -> x)',
 "select list_transform([[1, 2], [3]], x -> list_transform(x, y -> y + len(x)))","select list_transform(list_filter([1, 2, 3], x -> x > 1), x -> x * 2)","select list_transform([[1]], x -> list_transform(x, lambda y: y))","select list_transform([[1]], lambda x: list_transform(x, y -> y))",
 f"select k, list_transform(l, x -> x + k) from {T} order by k",f"select list_transform(l, k -> k + 1) from {T} order by t.k",f"select list_transform([j], x -> (x -> 'a'))::varchar from {T} order by k",f"select list_transform([j], x -> json_extract(x, '$.a[0]')) from {T} order by k",f"select list_transform(l, x -> (j -> 'a'))::varchar from {T} order by k",f"select list_transform([j], x -> x ->> 'a') from {T} order by k",
 f"select k % 2 as m, list_transform(list(k order by k), x -> x + 1) from {T} group by all order by 1",f"select list_transform(l, x -> x + 1) as r, count(*) from {T} group by list_transform(l, x -> x + 1) order by all",f"select sum(len(list_filter(l, x -> x > k))) from {T} where len(list_filter(l, x -> x > 1)) > 0",
 "with q as (select list_transform([1], x -> x) as r) select * from q union all select list_transform([2], x -> x) order by all","select (select max(v) from (select unnest(list_transform([1, 5], x -> x)) as v))",
 "select columns(c -> c like 'a%') from (select 1 as aa, 2 as ab, 3 as b)","select columns(c -> c = 'aa') from (select 1 as aa, 2 as ab)","select max(columns(c -> c like 'a%')) from (select 1 as aa, 2 as ab)",
 "select columns(lambda c: c like 'a%') from (select 1 as aa, 2 as ab, 3 as b)","select list_transform([1, 2], lambda x: x + 1)",
 "create temp macro plus(l, y) as list_transform(l, x -> x + y); select plus([1, 2], 5)","create temp table u as select list_transform([1, 2], x -> x + 1) as r; select r from u","create temp view v as select list_transform([1, 2], x -> x + 1) as r; select r from v","prepare p as select list_transform([1, 2], x -> x + $1::int); execute p(3)",
 # The operator of JSON.
 f"select j -> 'a', j -> '$.a[0]', j -> 'a' -> 0 from {T} order by k",f"select k from {T} where (j -> 'a') = '1'","select list_transform(['{\"a\": 1}'], lambda x: x -> 'a')","select list_transform(['{\"a\": 1}'::json], lambda x: x -> 'a')","select list_sort([3, 1]), '{\"a\": 1}'::json -> 'a'","select [x -> 'a' for x in ['{\"a\": 1}'::json]]",
 # Refused in every mode.
 "select list_transform([1], x -> x -> 'a')","select list_transform([1], x -> x -> 'a' -> 0)","select list_transform([1], 'a' -> 1)","select list_transform([1], (x, 'a') -> 1)","select list_transform([1], x.y -> 1)","select list_transform([1], (x + 1) -> 1)","select columns('a' -> 'b') from (select 1 as a)",
 "select list_transform([1], (x, x) -> 1)","select list_transform([1], (x, y, z) -> 1)","select list_transform([1], x ->> 1)","select x -> 1","select abs(x -> x)","select list_sort([1], x -> x)","select list_transform([1], json_extract(x, 'a'))","select list_transform([1], x -> (select 1))","select list_reduce([1], x -> x)","select list_transform(null, x -> x)",
]
SETTINGS=["select current_setting('lambda_syntax')","select count(*) from duckdb_settings() where name = 'lambda_syntax'"]+[s+"; select current_setting('lambda_syntax')" for s in [
 "set lambda_syntax='ENABLE_SINGLE_ARROW'","set lambda_syntax='enable_single_arrow'","set lambda_syntax=enable_single_arrow","set global lambda_syntax='DISABLE_SINGLE_ARROW'","set session lambda_syntax='DISABLE_SINGLE_ARROW'","pragma lambda_syntax='enable_single_arrow'","set lambda_syntax to 'Default'",ON+"reset lambda_syntax",
 "set lambda_syntax='x'","set lambda_syntax=1","set lambda_syntax=''","set lambda_syntax=null","set lambda_syntax='x -> y'"]]+[
 "set lambda_syntax='enable_single_arrow'; select list_transform([1], x -> x)",ON+"reset lambda_syntax; select list_transform([1], x -> x)",ON+"create temp view v as select list_transform([1, 2], x -> x) as r; reset lambda_syntax; select r from v",ON+"set lambda_syntax='DEFAULT'; select list_transform([1], x -> x)"]
# Messages that say the same in both. Of two errors in one query, iceblood may report the other.
TOLD=['Deprecated lambda arrow','Invalid lambda parameters']
def theirs(q):
    c=duckdb.connect()
    try:
        r=c.execute(q)
        return [tuple('NULL' if v is None else v for v in x) for x in r.fetchall()],''
    except duckdb.Error as e: return None,str(e)
def ours(q):
    p=subprocess.run([B,q],capture_output=True,text=True,encoding='utf-8')
    return (list(csv.reader(io.StringIO(p.stdout))) if p.returncode==0 else None),p.stderr
def same(want,got):
    # DuckDB gives values and iceblood text, so DuckDB says what the text of each value is.
    show=lambda v: v if isinstance(v,str) else duckdb.execute('select cast(? as varchar)',[v]).fetchone()[0]
    return [[show(v) for v in r] for r in want]==got[len(got)-len(want):]
bad=runs=0
for q in [m+q for m in MODES for q in QUERIES]+SETTINGS:
    runs+=1; (want,said),(got,err)=theirs(q),ours(q)
    if (want is None)!=(got is None) or want is not None and not same(want,got): bad+=1; print('DIFFERENT',q,'\n   duckdb',want,said[:120],'\n   ours  ',got,err[:200]); continue
    if 'panic' in err: bad+=1; print('PANIC',q,err[:200])
    for t in TOLD:
        if want is None and t in said and t not in err: bad+=1; print('SAYS',q,'\n   duckdb',said[:200],'\n   ours  ',err[:200])
print(f'lambda_syntax {runs} bad {bad}'); sys.exit(bad>0)
