# session.py BIN: scripts with SET, variables, macros and prepared statements, whose last statement gives the same in DuckDB.
import csv,io,os,subprocess,sys,tempfile,duckdb
B=sys.argv[1]; D=tempfile.mkdtemp().replace('\\','/'); P=f'{D}/t.parquet'
duckdb.execute(f"copy (select i as id, i%3 as g, case when i%4>0 then i*2 end as x, 'n'||i as s from range(12) r(i)) to '{P}'"); duckdb.execute(f"copy (select 100 as id, 9 as g, 1 as x, 'z' as s) to '{D}/u.parquet'")
T=f"'{P}'"
SAME=[
 "set variable v = 5; select getvariable('v') + 1, getvariable('V'), getvariable('w') is null",
 f"set variable v = (select max(x) from {T}); select id from {T} where x = getvariable('v')",
 "set variable v = (select 7); set variable v = getvariable('v') + 1; select getvariable('v')",
 "set variable d = date '2024-02-29' + 1; select getvariable('d'), getvariable('d') + interval 1 month, typeof(getvariable('d'))",
 "set variable l = [1, 2, 3]; select list_sum(getvariable('l')), 2 in getvariable('l'), getvariable('l')[2]",
 "set variable l = (select list(a order by a) from (values ('a, b'), ('c''d'), (''), ('null'), (null)) t(a)); select getvariable('l'), len(getvariable('l')), getvariable('l')[2]",
 "set variable s = {'a': 1, 'b': 'x, y'}; select getvariable('s').a, getvariable('s').b, getvariable('s')",
 "set variable m = map {'k, 1': [1, 2], 'z': []}; select getvariable('m')['k, 1'], getvariable('m')",
 "set variable n = [[1, 2], [3]]; select getvariable('n')[1][2]",
 "set variable q = (select [{'a': 'it''s', 'b': null}, {'a': '\"', 'b': 2}]); select getvariable('q')[1].a, getvariable('q')[2].a, getvariable('q')[2].b, getvariable('q')[1].b is null",
 "set variable e = (select []::int[]); select len(getvariable('e')), getvariable('e')",
 "set variable f = 0.1::double + 0.2::double; select getvariable('f') = 0.1::double + 0.2::double",
 "set variable t = timestamp '2024-01-02 03:04:05.678901'; select getvariable('t'), year(getvariable('t'))",
 "set variable c = 12.50::decimal(6,2); select getvariable('c'), typeof(getvariable('c'))",
 "set variable b = 'a\\x00b'::blob; select octet_length(getvariable('b'))",
 "set variable v = 5; reset variable v; select getvariable('v')",
 f"set variable f = [{T}, '{D}/u.parquet']; select count(*) from read_parquet(getvariable('f'))",
 f"set variable f = (select list(p) from (values ({T}), ('{D}/u.parquet')) t(p)); select count(*) from read_parquet(getvariable('f'))",
 f"set variable c = ['id', 'x']; select columns(getvariable('c')) from {T} order by id limit 3",
 f"set variable c = (select list(n) from (values ('id'), ('g')) t(n)); select sum(columns(getvariable('c'))) from {T}",
 f"set variable n = 4; select id from {T} order by id limit getvariable('n')",
 "create macro add1(a) as a + 1; select add1(2), add1(add1(2)), ADD1(3)",
 "create macro f(a, b := 10) as a * b; select f(2), f(2, 3), f(2, b := 4), f(b := 5, a := 6)",
 "create macro f(a) as a, (a, b) as a + b, (a, b, c) as a + b + c; select f(1), f(1, 2), f(1, 2, 3)",
 "create or replace macro f(a) as a; create or replace macro f(a) as a || '!'; select f('x')",
 "create macro if not exists f(a) as a; create macro if not exists f(a) as a || '!'; select f('x')",
 "create function f(a) as a; drop function f; create macro f(a) as -a; select f(3)",
 "drop macro if exists nothing; select 1",
 f"create macro mean(v) as sum(v) / count(v); select g, mean(x) from {T} group by g order by g",
 f"create macro mean(v) as sum(v) / count(v); create macro twice(v) as mean(v) * 2; select g, twice(x + 1) from {T} group by all having twice(x) > 1 order by all",
 f"create macro run(v, o) as sum(v) over (order by o); select id, run(x, id) from {T} order by id",
 f"create macro other(k) as (select max(id) from {T} where g = k); select g, other(g) from (select distinct g from {T}) order by g",
 f"create macro other(k) as (select max(id) from {T} where g = k); create macro pair(k) as (select min(id) + other(k) from {T} where g >= k); select g, pair(g), pair(q.g) from (select distinct g from {T}) q order by g",
 f"create macro best(k) as table select id, x from {T} where g = k order by x desc nulls last limit 1; select q.g, b.id, b.x from (select distinct g from {T}) q, best(q.g) b order by all",
 "create macro f(x) as list_transform([1, 2], lambda y: y + x); select f(10)",
 "create macro f(x) as list_transform([1, 2], lambda x: x * 2); select f(10)",
 "create macro f(x) as case when x > 0 then 'pos' when x < 0 then 'neg' else 'zero' end; select f(1), f(-1), f(0), f(null)",
 f"create macro top(n) as table select id, x from {T} order by x desc nulls last, id limit n; select * from top(3)",
 f"create macro top(n) as table select id from {T} where g = n; select a.id, b.id from top(1) a join top(2) b on a.id + 1 = b.id order by all",
 f"create macro by_file(f, k := 1) as table from read_parquet(f) where g = k; select count(*), sum(id) from by_file({T}, k := 2)",
 f"create macro m(a) as table select a as v, (select count(*) from {T} where g = a) as n; select * from m(1) union all select * from m(2) order by all",
 "create macro seq(n) as table with recursive r(i) as (select 1 union all select i + 1 from r where i < n) select * from r; select sum(i) from seq(5)",
 "create macro m(a) as table select * from range(a) t(i); select count(*) from m(3), m(4) b",
 f"create macro p(k) as table pivot (select g, id from {T} where id < k) on g in (0, 1) using sum(id); select * from p(4), p(8) b",
 "create macro f(a integer) as a + 1; select f(41)",
 "create macro st(s) as s.a + 1; select st({'a': 2})",
 "create macro main.f(a) as a; select f(1)",
 f"prepare q as select id from {T} where g = ? and id > ? order by id; execute q(1, 3)",
 f"prepare q as select id, $2 from {T} where g = $1 order by id; execute q(1, 'k')",
 f"prepare q as select id from {T} where g = $grp and id > $least order by id; execute q(least := 3, grp := 1)",
 "prepare q as select 1 + 1; execute q",
 "prepare q as select $1::date + 1; execute q('2024-02-28')",
 f"create macro f(a) as a * 2; prepare q as select sum(f(x)) from {T} where id < ?; execute q(3 + 2)",
 "prepare q as select 1; deallocate q; prepare q as select 2; execute q",
 "prepare q as select ?; deallocate prepare q; select 3",
 f"set default_null_order = 'nulls_first'; select x from {T} order by x limit 4",
 f"set null_order = 'sqlite'; select x from {T} order by x desc limit 4",
 f"set default_null_order = 'postgres'; select x from {T} order by x desc limit 4",
 f"set default_null_order = 'nulls_first'; select list(x order by x), first_value(x) over (order by x) from {T} group by x order by all desc limit 2",
 f"set default_null_order to 'nulls_first'; reset default_null_order; select x from {T} order by x limit 4",
 "set threads = 2; select current_setting('threads')", "set threads to 3; set global threads = 1; select current_setting('worker_threads')", "pragma threads=2; select current_setting('threads')",
 "set enable_progress_bar = false; pragma disable_progress_bar; set preserve_insertion_order = false; set global memory_limit = '1GB'; set timezone = 'UTC'; set time zone 'UTC'; select 1",
 "select $$it's$$, $tag$a $$ b$tag$, $$$$",
]
FAIL=["select getvariable(s) from (values ('a')) t(s)","create macro f(a) as a; create macro f(a) as a","create macro f(a) as a; select f(1, 2)","create macro f(a) as f2(a); create macro f2(a) as f(a); select f(1)","drop macro nothing","create macro f(a, a) as a","create macro f(a := 1, b) as a","create macro f(a) as table select a; select f(1)","set no_such_option = 1","select current_setting('no_such_option')","execute nothing","prepare q as select ?; execute q","prepare q as select ?; execute q(1, 2)","select $name","set threads = 0","set memory_limit = 'lots'","create macro f(a) as a; select f(distinct 1)","deallocate nothing","set default_null_order = 'middle'","create macro f(a) as a; drop macro f; select f(1)"]
def text(v):
    if v is None: return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.10g'%float(v)
    except (ValueError,TypeError): return str(v)
def ours(q):
    p=subprocess.run([B,q],capture_output=True,text=True,encoding='utf-8')
    return p.returncode,[[text(None if v=='NULL' else v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:]],p.stderr.strip().split('\n')[0]
def shown(q):
    c=duckdb.connect(); ss=duckdb.extract_statements(q)
    for s in ss[:-1]: c.execute(s)
    last=ss[-1].query.strip().rstrip(';')
    if last.startswith('execute'): return [[text(str(v) if v is not None else None) for v in r] for r in c.execute(last).fetchall()]
    names=[f'c{i}' for i in range(len(c.execute(last).description))]
    return [[text(v) for v in r] for r in c.execute(f"select {', '.join(f'cast({n} as varchar)' for n in names)} from ({last}) q({', '.join(names)})").fetchall()]
bad=0
for q in SAME:
    try: want=shown(q)
    except Exception as e: print('DUCKDB REFUSES',q[:150],str(e)[:150]); bad+=1; continue
    code,got,err=ours(q)
    if code or got!=want: bad+=1; print('DIFFERENT',q.replace(D,'')[:200],'\n   duckdb',str(want)[:200],'\n   ours  ',str(got)[:200],err[:200])
for q in FAIL:
    try: shown(q); print('DUCKDB TAKES',q); bad+=1
    except Exception: pass
    code,got,err=ours(q)
    if code==0 or 'panic' in err: bad+=1; print('SHOULD FAIL',q,got,err)
    elif '-v' in sys.argv: print(q,'=>',err)
print(f'session {len(SAME)+len(FAIL)} bad {bad}')
sys.exit(bad>0)
