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
 f"create temp table x as select id, g, s from {T}; select count(*), sum(x.id), max(X.s) from x",
 "create temp table x (a integer, b varchar default 'q'); insert into x values (1, 'a'), (2, 'b'); insert into x (a) values (3); update x set b = b || '!' where x.a > 1; delete from x where a = 1; select x.a, b from x order by a",
 "create temporary table x as select 1 as a; create or replace temp table x as select a + 1 as a from x; select * from temp.x",
 "create temp table x as select 1 as a; create temp table if not exists x as select 2 as a; insert into temp.x select a + 5 from x; select a from x order by a",
 "create temp table x as select 1 as a; with x as (select a + 10 as a from x) select a from x",
 "create temp table x as select 1 as a; with y as (select a + 10 as a from x), x as (select 7 as a) select x.a, y.a from x, y",
 "create temp table x as select 1 as a; with recursive x(n) as (select 1 union all select n + 1 from x where n < 4) select sum(n) from x",
 "create temp table x as select 1 as a, 2 as b; merge into x using (values (1, 5), (2, 6)) s(a, b) on x.a = s.a when matched then update set b = s.b when not matched then insert values (s.a, s.b); select * from x order by a",
 "create temp table x as select 1 as a; alter table x add column c varchar; alter table x rename to y; update y set c = 'k'; select y.* from y",
 "create temp table x as select 1 as a; drop table x; create temp table x as select 2 as a; truncate x; select count(*) from x",
 "create temp table x as select i as a from range(5) r(i); create macro n(k) as (select count(*) from x where a < k); create macro f(k) as table select a from x where a > k; select n(3), (select sum(a) from f(2))",
 "create temp table x as select i as a from range(5) r(i); create temp table y as select a, a * 2 as b from x; select x.a, y.b from x join y using (a) where x.a in (select a from y where b > 4) order by 1",
 "create temp table x as select 1 as a; prepare q as select a + ? as v from x; execute q(10)",
 f"create temp view v as select id, x from {T} where g = 1; select count(*), sum(v.x) from v",
 f"create temp table x as select 1 as a; create temp view v as select a from x; insert into x values (2); select sum(a) from v",
 f"create temp table x as select 1 as a; create temp view v as select a from x; with x as (select 50 as a) select v.a, x.a from v, x",
 f"create temp view v(p, q) as select id, x from {T} where g = 1; create temp view w as select p from v where q is not null; select sum(p) from w where p > (select min(p) from v)",
 f"set variable k = 1; create temp view v as select count(*) as n from {T} where g < getvariable('k'); set variable k = 2; select n from v",
 "create temp view v as select 1 as a; create or replace temp view v as select 2 as a; create temp view if not exists v as select 3 as a; select a from v",
 "create temp table x as select 1 as a; begin; insert into x values (2); update x set a = a * 10; create temp table y as select 7 as b; rollback; create temp table y as select sum(a) as b from x; select b from y",
 "create temp table x as select 1 as a; begin; insert into x values (2); create temp table y as select sum(a) as b from x; insert into y select b + 1 from y; commit; select b from y union all select a from x order by 1",
 "create temp table x as select 1 as a; begin; drop table x; create temp table x as select 'k' as b; create temp view v as select b from x; rollback; select a from x",
 "create temp table x as select 1 as a; begin; create or replace temp table x as select a + 1 as a from x; alter table x rename to z; commit; select a from z",
 "create macro f(a) as a + 1; begin; create or replace macro f(a) as a + 2; rollback; select f(1)",
 "set variable k = 1; prepare q as select getvariable('k') as v; begin; set variable k = 2; rollback; execute q",
 "create temp view v as select 1 as a; drop view v; create temp table v as select 2 as a; select a from v",
 "create temp table x as select [1, 2] as l, {'a': 1} as s, map {'k': 1} as m, date '2024-01-02' as d, 1.5::decimal(5,2) as n, true as b; select l, s, m, d, n, b from x",
 "create temp table t as select 1 as a, 'x' as b; from (describe t)",
 "create temp table t as select 1 as a, 'x' as b; select column_name, d.null from (describe select a + 1 as z, b from t) d where d.column_type = 'INTEGER'",
 "create temp table t as select 1 as a, 'x' as b; from (summarize t)",
 f"select max(approx_unique), count(*) from (summarize select g, x from {T})",
 "create temp table t as select 1 as a; create temp view v as select 1 as b; select name from (show tables) order by name",
 "create temp table t as select 1 as a; select name, column_names, temporary from (show all tables)",
 "with c as (select 1 as q, 'x' as r) from (describe c)",
 "with c as (select 1 as q, 'x' as r) from (describe select r from c)",
 "create temp table t as select 1 as a, 'x' as b; with d as (describe t) select x.column_name, y.column_type from d x join d y using (column_name) order by 1",
 "create temp table t as select 1 as a, 'x' as b; select (select count(*) from (desc t)), (select p from (describe t) as d(p, q) where q = 'VARCHAR')",
 "create temp table t as select 1 as a, 'x' as b; create temp view v as from (describe t); alter table t add column c double; select count(*) from v",
 "create temp table t as select 1 as a; create macro kinds(n) as table select column_type from (describe from query_table(n)); from kinds('t')",
 f"from query('select g + 1 as z from ''{P}''') order by z",
 "create temp table t as select 1 as a; with c as (select 5 as q) select * from query('from c'), query_table('t'), query_table('c') z",
 "create temp table t as select 1 as a, 2 as b; create temp table u as select 3 as b, 4 as a; from query_table(['t', 'u']) order by 1",
 "create temp table t as select 1 as a, 2 as b; create temp table u as select 3 as b, 4 as a; from query_table(['t', 'u'], true) order by 1",
 "create temp table t as select 1 as a; set variable n = 't'; select k.a from query('from ' || getvariable('n')) as k(a)",
 "create temp table t as select 1 as a; create macro big(n, w) as table from query('select * from ' || n || ' where ' || w); select count(*) from big('t', 'a > 0')",
 "create temp table t as select 1 as a; select (select max(a) from query('from t')), (from query('values (7)'))",
 "from query('values (1), (2)')",
 f"select count(*) from read_parquet('{D}/' || 't' || '.parquet')",
 "select $$it's$$, $tag$a $$ b$tag$, $$$$",
 "create type mood as enum ('sad', 'ok', 'happy'); select v::mood, typeof(v::mood), v::mood < 'happy'::mood from (values ('happy'), ('sad'), ('ok')) t(v) order by v::mood",
 "create type mood as enum ('sad', 'ok', 'happy'); select enum_range(null::mood), enum_code('happy'::mood), try_cast('q' as mood), 'ok'::MOOD",
 "create type pt as struct(x integer, y varchar); select {'x': 1, 'y': 'k'}::pt, typeof(null::pt), ({'x': 1, 'y': 'k'}::pt).y",
 "create type num as decimal(10, 2); select 1.234::num, typeof(1::num), [1, 2.567]::num[], cast('3' as num)",
 "create type mood as enum ('b', 'a'); create type pair as struct(m mood, n integer); select {'m': 'a', 'n': 1}::pair, [{'m': 'b', 'n': 2}]::pair[]",
 "create type ints as integer[]; select [[1, 2], [3]]::ints[], typeof(null::ints[]), ['1', '2']::ints",
 "create type trio as integer[3]; select [1, 2, 3]::trio",
 "create type u as union(a integer, b varchar); select 1::u, union_tag('x'::u)",
 "create type a as integer; create type b as a; create or replace type b as varchar; select typeof(1::a), typeof(1::b)",
 "create type e as enum (select x from (values ('q'), ('p'), ('q'), (null)) v(x)); select enum_range(null::e), 'p'::e > 'q'::e",
 "create type e as enum (select i from range(3) r(i)); select enum_range(null::e)",
 "create type if not exists e as enum ('z'); create type if not exists e as enum ('y'); select enum_range(null::e)",
 "create temp type e as enum ('z'); drop type e; create type e as integer; select typeof(1::e)", "drop type if exists nothing; select 1",
 "create type num as decimal(6, 1); create temp table t (a num, b num[], c struct(k num)); insert into t values (1.26, [2, 3.33], {'k': 4}); select a, b, c, typeof(a), typeof(b), typeof(c) from t",
 "create type num as decimal(6, 1); create temp table t as select 1 as a; alter table t add column b num; alter table t alter column a type bigint; update t set b = 2.25; select a, b, typeof(b) from t",
 "create type mood as enum ('sad', 'ok'); create temp view v as select 'ok'::mood as m; select m, enum_code(m) from v",
 "create type num as decimal(6, 1); create macro f(a num) as a; create macro g(a) as a::num; select f(1.26), g(3)",
 "create type num as decimal(6, 1); prepare q as select $1::num; execute q(1.26)",
 "create type mood as enum ('sad', 'ok', 'happy'); create temp table t as select * from (values ('happy', 1), ('sad', 2), ('ok', 3), ('happy', 4)) v(m, n); select m::mood as k, sum(n), row_number() over (order by m::mood desc) from t group by k order by k",
 "create type a as integer; begin; create type b as varchar; drop type a; rollback; create type b as double; select typeof(1::a), typeof(1::b)",
 "create type \"My Type\" as integer; select typeof(1::\"my type\")",
 "create sequence s; select nextval('s'), nextval('s') from range(3)",
 "create sequence s; select nextval('s') from range(3); select currval('s'), nextval('S'), nextval('main.s')",
 "create sequence s; select nextval('s') from range(5) where range > 2",
 "create sequence s start with 9 increment by -3 minvalue 1 maxvalue 10 cycle; select nextval('s') from range(8)",
 "create sequence s increment 5 minvalue 0 maxvalue 12 cycle; select nextval('s') from range(6)",
 "create sequence s increment by -1; select nextval('s') from range(3)", "create sequence s minvalue -5; select nextval('s')",
 "create sequence s no cycle no minvalue no maxvalue start 4; select nextval('s'), currval('s')",
 "create sequence s; select setval('s', 5); select nextval('s'); select setval('s', 5, false); select nextval('s'), setval('s', null)",
 "create sequence s; select setval('s', (select max(range) from range(30))), nextval('s')",
 "create sequence s; create sequence if not exists s start 9; create or replace sequence s start 7; select nextval('s')",
 "create sequence s; drop sequence s; drop sequence if exists s; create temp sequence s start 3; select nextval('s')",
 "create sequence s; begin; select nextval('s'); rollback; select nextval('s')",
 "create sequence s; begin; create sequence r; drop sequence s; rollback; create sequence r start 5; select nextval('s'), nextval('r')",
 "create sequence s; create temp table t as select nextval('s') as id, 'n' || range as n from range(5); insert into t select nextval('s'), 'more' from range(2); insert into t values (nextval('s'), 'x'), (nextval('s'), 'y'); select * from t order by id",
 "create sequence s; create temp table t as select 0 as id, range as n from range(5); update t set id = nextval('s') where n > 1; select count(distinct id), min(id), max(id) from t",
 "create sequence s; select x, x, y from (select nextval('s') as x, range as y from range(3)) order by y",
 "create sequence s; select nextval('s') as a from range(3) order by a desc",
 "create sequence s; select sum(nextval('s')) from range(100000)",
 "create sequence s; select sum(a), count(distinct a), max(a) from (select nextval('s') as a, range from range(300000)) where a % 2 = 0",
 "create sequence s; with t as (select nextval('s') as a from range(3)) select sum(x.a), sum(y.a) from t x join t y on x.a = y.a",
 "create sequence s; create temp view v as select nextval('s') as a; from v; from v; select a from v",
 "create sequence s; create macro next_id() as 'id-' || nextval('s'); select next_id() from range(3)",
 "create sequence s; prepare q as select nextval('s') + ?; execute q(10); execute q(100)",
 "create sequence s start 9223372036854775806; select nextval('s'); select nextval('s')",
 "create sequence s; select case when range = 1 then nextval('s') when range > 3 then -nextval('s') else 0 end from range(6)",
 "create sequence s; select coalesce(x, nextval('s')) from (values (10), (null), (20), (null)) t(x)",
 "create sequence s; select x, ifnull(x, case when x is null then nextval('s') end), nextval('s') from (values (10), (null), (20), (null)) t(x)",
 "create sequence s; select nextval('s'), v from (values (3), (1), (2)) t(v) order by v",
 "create sequence s; select nextval('s') as n, v from (select v from (values (3), (1), (2)) t(v) order by v) where v > 1 order by n",
 "create sequence s; select nextval(null), currval(null) is null",
 "create sequence s; create temp table t as select nextval('s') as id, v from (select range as v from range(200000) order by hash(range)); select count(*) from (select id, v, lag(hash(v)) over (order by id) as h from t) where h > hash(v)",
 "create sequence \"My Seq\"; select nextval('\"My Seq\"')",
 # rowid
 "create temp table t as select i, 'a' || i % 3 as s from range(8) r(i); select rowid, * from t order by 1 limit 3",
 "create temp table t as select i, 'a' || i % 3 as s from range(8) r(i); insert into t values (20, 'b'), (21, 'b'); select rowid, i from t where rowid > 6 order by rowid",
 "create temp table t as select i, 'a' || i % 3 as s from range(8) r(i); delete from t where rowid not in (select min(rowid) from t group by s); select * from t order by i",
 "create temp table t as select i, 'a' || i % 3 as s from range(8) r(i); update t set i = i * 10 + rowid where rowid > 5; select * from t order by i",
 "create temp table t as select i from range(8) r(i); create temp table u as select 3 as k union all select 4; select t.rowid, x.rowid from t join u x on t.rowid = x.k order by 1",
 "create temp table t as select i from range(8) r(i); select i, rowid from t join (select 2 as rowid) x using (rowid)",
 "create temp table t as select i from range(8) r(i); create temp view v as select rowid as r, i from t; select * from v where r = 2",
 "create temp table t as select i from range(8) r(i); with c as (select rowid, i from t) select rowid, i from c where rowid = 5",
 "create temp table t as select i from range(8) r(i); select i as rowid from t where rowid = 2",
 "create temp table t as select i from range(8) r(i); select count(rowid), min(rowid), max(rowid), typeof(any_value(rowid)) from t",
 "create temp table t(rowid varchar); insert into t values ('mine'); select rowid, * from t",
 "create temp table t as select i from range(8) r(i); select (select rowid from t x where x.i = t.i + 1) from t where rowid = 1",
 "create temp table t as select i from range(3) r(i); select rowid from t group by rowid order by rowid",
 "create temp table t as select i from range(3) r(i); create temp table u as from t; select i, rowid from t union all select i, rowid + 10 from u order by all",
]
FAIL=["create temp table t as select 1 as i; select rowid from (select i from t)","create temp table t as select 1 as i; create temp view v as from t; select rowid from v","create temp table t as select 1 as i; with c as (from t) select rowid from c","create temp table t as select 1 as i; select rowid from t a, t b","create temp table t as select 1 as i; update t set rowid = 1","create temp table t as select 1 as i; insert into t(rowid) values (1)","create temp table t as select 1 as i; select columns('row.*') from t","create temp table t as select 1 as i; select * exclude (rowid) from t","select rowid from range(3)","create sequence s; create sequence s","create sequence s start 0","create sequence s increment 0","create sequence s minvalue 5 maxvalue 5","create sequence s start 7 maxvalue 5","create sequence s start 1 start 2","create sequence s; select currval('s')","select nextval('s')","create sequence s; select nextval(range::varchar) from range(3)","create sequence s maxvalue 3; select nextval('s') from range(5)","create sequence s; select setval('s', 0)","drop sequence s","create sequence s; drop sequence s; select nextval('s')","create sequence s increment -1 minvalue -2; select nextval('s') from range(3)","create type e as enum ('a', 'a')","create type e as integer; create type e as varchar","create type varchar as integer","create type e as nothing","create type e as enum (select 1, 2)","drop type nothing","create type e as enum ('a'); select 'b'::e","create type e as integer; drop type e; select 1::e","select 1::e","from query('select 1; select 2')","from query('create table q as select 1')","from query(null)","from query_table([])","from query_table('(select 1)')","from (explain select 1)","create temp table x as select 1 as a; create temp table x as select 1 as a","create temp view v as select nope","create temp view v as select 1 as a; drop view v; from v","create temp table x as select 1 as a; drop table x; from x","create temp view v as select 1 as a; insert into v values (1)","create temp table a.b.c as select 1 as x","select getvariable(s) from (values ('a')) t(s)","create macro f(a) as a; create macro f(a) as a","create macro f(a) as a; select f(1, 2)","create macro f(a) as f2(a); create macro f2(a) as f(a); select f(1)","drop macro nothing","create macro f(a, a) as a","create macro f(a := 1, b) as a","create macro f(a) as table select a; select f(1)","set no_such_option = 1","select current_setting('no_such_option')","execute nothing","prepare q as select ?; execute q","prepare q as select ?; execute q(1, 2)","select $name","set threads = 0","set memory_limit = 'lots'","create macro f(a) as a; select f(distinct 1)","deallocate nothing","set default_null_order = 'middle'","create macro f(a) as a; drop macro f; select f(1)"]
def text(v):
    if v is None: return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.10g'%float(v)
    except (ValueError,TypeError): return str(v)
def marked(q):
    # Everything before the last statement may print too, so a mark goes in front of that one.
    last=duckdb.extract_statements(q)[-1].query.strip().rstrip(';'); i=q.rindex(last)
    return q[:i]+"select 'the last' as mark; "+q[i:]
def after(rows):
    # What follows the mark, without the names of the columns.
    return rows[rows.index(['the last'])+2:] if ['the last'] in rows else rows[1:]
def ours(q):
    p=subprocess.run([B,q],capture_output=True,text=True,encoding='utf-8')
    return p.returncode,[[text(None if v=='NULL' else v) for v in r] for r in after(list(csv.reader(io.StringIO(p.stdout))))],p.stderr.strip().split('\n')[0]
def shown(q):
    c=duckdb.connect(); ss=duckdb.extract_statements(q)
    for s in ss[:-1]: c.execute(s)
    last=ss[-1].query.strip().rstrip(';')
    if last.startswith('execute'): return [[text(str(v) if v is not None else None) for v in r] for r in c.execute(last).fetchall()]
    # Asking for the columns alone takes no number from a sequence.
    names=[f'c{i}' for i in range(len(c.execute('describe '+last).fetchall()))]
    return [[text(v) for v in r] for r in c.execute(f"select {', '.join(f'cast({n} as varchar)' for n in names)} from ({last}) q({', '.join(names)})").fetchall()]
bad=0
for q in SAME:
    try: want=shown(q)
    except Exception as e: print('DUCKDB REFUSES',q[:150],str(e)[:150]); bad+=1; continue
    code,got,err=ours(marked(q))
    if code or got!=want: bad+=1; print('DIFFERENT',q.replace(D,'')[:200],'\n   duckdb',str(want)[:200],'\n   ours  ',str(got)[:200],err[:200])
for q in FAIL:
    try: shown(q); print('DUCKDB TAKES',q); bad+=1
    except Exception: pass
    code,got,err=ours(q)
    if code==0 or 'panic' in err: bad+=1; print('SHOULD FAIL',q,got,err)
    elif '-v' in sys.argv: print(q,'=>',err)
print(f'session {len(SAME)+len(FAIL)} bad {bad}')
sys.exit(bad>0)
