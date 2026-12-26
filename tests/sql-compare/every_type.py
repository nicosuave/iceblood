"""Every operator over the smallest and largest value of each type, as DuckDB's test_all_types() has them, in a CTE, a Parquet file and
a table, against DuckDB: python3 tests/sql-compare/every_type.py BIN"""
import os, sys, tempfile
os.environ['ICEBLOOD_BINARY'] = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../python/src'))
import duckdb, iceblood

c = duckdb.connect()
c.execute("set timezone = 'UTC'")
D='🦆'*6
nul="NULL"
arr="[42, 999, NULL, NULL, -42]"; varr=f"['{D}', 'goose', NULL, '']"
s0="{'a': NULL::INTEGER, 'b': NULL::VARCHAR}"; s1=f"{{'a': 42, 'b': '{D}'}}"
f0="[NULL, 2, 3]"; f1="[4, 5, 6]"; v0="['a', NULL, 'c']"; v1="['d', 'e', 'f']"
C=[]
def t(name,typ,a,b,quote=True):
    q=(lambda x:"'"+x+"'") if quote else (lambda x:x)
    C.append((name,typ,q(a),q(b)))
t('bool','BOOLEAN','false','true',False)
for n,ty,lo,hi in [('tinyint','TINYINT',-2**7,2**7-1),('smallint','SMALLINT',-2**15,2**15-1),('int','INTEGER',-2**31,2**31-1),('bigint','BIGINT',-2**63,2**63-1),('hugeint','HUGEINT',-2**127,2**127-1),('uhugeint','UHUGEINT',0,2**128-1),('utinyint','UTINYINT',0,255),('usmallint','USMALLINT',0,65535),('uint','UINTEGER',0,2**32-1),('ubigint','UBIGINT',0,2**64-1)]: t(n,ty,str(lo),str(hi))
row=c.execute("select bignum::varchar from test_all_types()").fetchall()
t('bignum','BIGNUM',row[0][0],row[1][0])
for n,ty,a,b in [('date','DATE','5877642-06-25 (BC)','5881580-07-10'),('time','TIME','00:00:00','24:00:00'),('timestamp','TIMESTAMP','290309-12-22 (BC) 00:00:00','294247-01-10 04:00:54.775806'),
 ('timestamp_s','TIMESTAMP_S','290309-12-22 (BC) 00:00:00','294247-01-10 04:00:54'),('timestamp_ms','TIMESTAMP_MS','290309-12-22 (BC) 00:00:00','294247-01-10 04:00:54.775'),('timestamp_ns','TIMESTAMP_NS','1677-09-22 00:00:00','2262-04-11 23:47:16.854775806'),
 ('time_tz','TIMETZ','00:00:00+15:59:59','24:00:00-15:59:59'),('timestamp_tz','TIMESTAMPTZ','290309-12-22 (BC) 00:00:00+00','294247-01-10 04:00:54.775806+00'),('timestamp_tz_ns','TIMESTAMPTZ_NS','1677-09-22 00:00:00+00','2262-04-11 23:47:16.854775806+00'),
 ('float','FLOAT','-3.4028234663852886e+38','3.4028234663852886e+38'),('double','DOUBLE','-1.7976931348623157e+308','1.7976931348623157e+308'),
 ('dec_4_1','DECIMAL(4,1)','-999.9','999.9'),('dec_9_4','DECIMAL(9,4)','-99999.9999','99999.9999'),('dec_18_6','DECIMAL(18,6)','-999999999999.999999','999999999999.999999'),('dec38_10','DECIMAL(38,10)','-'+'9'*28+'.'+'9'*10,'9'*28+'.'+'9'*10),
 ('uuid','UUID','00000000-0000-0000-0000-000000000000','ffffffff-ffff-ffff-ffff-ffffffffffff'),('interval','INTERVAL','00:00:00','83 years 3 months 999 days 00:16:39.999999')]: t(n,ty,a,b)
t('varchar','VARCHAR',f"'{D}'","'goo' || chr(0) || 'se'",False)
t('blob','BLOB',r'thisisalongblob\x00withnullbytes',r'\x00\x00\x00a')
t('bit','BIT','0010001001011100010101011010111','10101')
t('small_enum',"ENUM('DUCK_DUCK_ENUM', 'GOOSE')",'DUCK_DUCK_ENUM','GOOSE')
t('medium_enum',"ENUM("+", ".join(f"'enum_{i}'" for i in range(300))+")",'enum_0','enum_299')
t('large_enum',"ENUM('enum_0', 'enum_69999')",'enum_0','enum_69999')
def e(n,ty,a,b): t(n,ty,a,b,False)
e('int_array','INTEGER[]','[]',arr)
e('double_array','DOUBLE[]','[]',"['42', 'nan', 'inf', '-inf', NULL, '-42']")
e('date_array','DATE[]','[]',"['1970-01-01', 'infinity', '-infinity', NULL, '2022-05-12']")
e('timestamp_array','TIMESTAMP[]','[]',"['1970-01-01', 'infinity', '-infinity', NULL, '2022-05-12 16:23:45']")
e('timestamptz_array','TIMESTAMPTZ[]','[]',"['1970-01-01 00:00:00+00', 'infinity', '-infinity', NULL, '2022-05-12 23:23:45+00']")
e('varchar_array','VARCHAR[]','[]',varr)
e('nested_int_array','INTEGER[][]','[]',f"[[], {arr}, NULL, [], {arr}]")
S='STRUCT(a INTEGER, b VARCHAR)'
e('struct',S,s0,s1)
e('struct_of_arrays','STRUCT(a INTEGER[], b VARCHAR[])',"{'a': NULL, 'b': NULL}",f"{{'a': {arr}, 'b': {varr}}}")
e('array_of_structs',S+'[]','[]',f"[{s0}, {s1}, NULL]")
e('map','MAP(VARCHAR, VARCHAR)','MAP {}',f"MAP {{'key1': '{D}', 'key2': 'goose'}}")
e('union','UNION("name" VARCHAR, age SMALLINT)',"union_value(\"name\" := 'Frank')","union_value(age := 5::SMALLINT)")
e('fixed_int_array','INTEGER[3]',f0,f1); e('fixed_varchar_array','VARCHAR[3]',v0,v1)
e('fixed_nested_int_array','INTEGER[3][3]',f"[{f0}, NULL, {f0}]",f"[{f1}, {f0}, {f1}]")
e('fixed_nested_varchar_array','VARCHAR[3][3]',f"[{v0}, NULL, {v0}]",f"[{v1}, {v0}, {v1}]")
e('fixed_struct_array',S+'[3]',f"[{s0}, {s1}, {s0}]",f"[{s1}, {s0}, {s1}]")
e('struct_of_fixed_array','STRUCT(a INTEGER[3], b VARCHAR[3])',f"{{'a': {f0}, 'b': {v0}}}",f"{{'a': {f1}, 'b': {v1}}}")
e('fixed_array_of_int_list','INTEGER[][3]',f"[[], {arr}, []]",f"[{arr}, [], {arr}]")
e('list_of_fixed_int_array','INTEGER[3][]',f"[{f0}, {f1}, {f0}]",f"[{f1}, {f0}, {f1}]")
t('time_ns','TIME_NS','00:00:00','24:00:00')
g=c.execute("select geometry::varchar from test_all_types()").fetchall()
t('geometry','GEOMETRY',g[0][0],g[1][0])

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
