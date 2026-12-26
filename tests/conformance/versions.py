"""Two versions of iceblood share tables and views: each reads what the other wrote, then changes it.

    python3 versions.py OLD NEW [part of a case's name ..]

A case is a list of statements that make a table or a view, statements that change it, and queries. For each way round, one version runs the first list, both answer the queries, the other one runs the changes, and both answer again.
A feature that OLD lacks is made by NEW alone, and what OLD says of it is printed, not judged: it may refuse the table, and has to read the stored rows otherwise.
"""
import csv, io, os, shutil, subprocess, sys, tempfile

OLD, NEW = map(os.path.abspath, sys.argv[1:3]); ONLY = sys.argv[3:]; NAME = {OLD: 'old', NEW: 'new'}
ROWS = "select k, (k % 7)::int g, 'v' || k s, k * 1.25::double f, date '2020-01-01' + (k % 50)::int d, [k, null, 1] l, {'a': k::int, 'b': 'b' || k} st, map {'x': k} m, (k * 1.01)::decimal(18, 4) n, timestamp '2024-01-01' + interval (k) hour t from range(300) z(k)"
SEE = ['select * from t order by all', 'select count(*), sum(k), min(s), max(f) from t', 'select g, count(*), sum(n) from t group by g order by g', 'select k from t where g = 3 and k > 100 order by k', 'describe t',
       "select * exclude (last_modified_ns) from (select 0 last_modified_ns, count(*) c from t.files)", 'select operation, count(*) from t.snapshots group by all order by all']
CHANGE = ['delete from t where k % 10 = 3', "update t set s = 'new', f = null where k % 10 = 4", 'insert into t by name select * replace (k + 1000 as k) from t where k < 20', 'alter table t add column x int', 'update t set x = 5 where g = 2', 'delete from t where g = 1',
          "merge into t using (select * from t where k < 40) o on t.k = o.k when matched and o.k % 2 = 0 then delete when matched then update set s = 'merged'", "call system.rewrite_data_files(table => 't', options => map {'rewrite-all': 'true'})", 'delete from t where k = 41']
W = lambda v, part='': f"create table t {part} with ('format-version' = '{v}') as {ROWS}"
CASES = {
    'plain_v2': ([W(2)], CHANGE, SEE), 'plain_v3': ([W(3)], CHANGE, SEE), 'parts_v2': ([W(2, 'partitioned by (g, month(d))')], CHANGE, SEE), 'parts_v3': ([W(3, 'partitioned by (bucket(4, k), truncate(1, s))')], CHANGE, SEE),
    'deleted_v2': ([W(2, 'partitioned by (g)'), 'delete from t where k % 5 = 0', "update t set s = 'u' where k % 9 = 1"], CHANGE, SEE), 'deleted_v3': ([W(3), 'delete from t where k % 5 = 0', "update t set s = 'u' where k % 9 = 1"], CHANGE, SEE),
    'evolved_v3': ([W(3), 'alter table t add column c int default 7', 'alter table t alter column g type bigint', 'alter table t rename column f to ff', "insert into t (k, g) values (5000, 1)", 'alter table t alter column c set default 8', 'alter table t add column st.z int'],
                   ['insert into t (k, g) values (5001, 2)', 'delete from t where c = 7 and k < 50', "update t set st = {'a': 1, 'b': 'q', 'z': 3} where k = 60", 'alter table t drop column m', 'insert into t (k) values (5002)'], ['select * from t order by all', 'select c, count(*) from t group by c order by c', 'describe t']),
    'refs': ([W(2), 'alter table t create tag a', 'delete from t where k < 100', 'alter table t create branch b', 'insert into t.branch_b (k) values (9000)'], ['insert into t.branch_b (k) values (9001)', "call system.fast_forward('t', 'main', 'b')", "alter table t create tag c"],
             ["select count(*) from t version as of 'a'", 'select count(*) from t.branch_b', 'select count(*) from t', 'select name, type from t.refs order by name']),
    'views': ([W(2), 'create view v as select g, count(*) c, sum(k) s from t group by g', "create view w (a, b) as select k, st.a + 1 from t where s like 'v1%'"], ['create or replace view v as select g, max(k) c from t group by g', 'create view u as select v.g, w.a from v join w on v.g = w.a % 7', 'delete from t where k < 5'],
              ['select * from v order by all', 'select * from w order by all', 'describe v']),
    'variant': (["create table t (k int, v variant) with ('format-version' = '3')", "insert into t select k, {'a': k, 'b': ['x' || k, 'x']}::variant from range(50) z(k)"], ["insert into t values (100, 'text'::variant)", 'delete from t where k < 10'], ['select k, v::varchar from t order by k', 'select sum(v.a::int) from t where k < 50']),
    'text_index': ([W(2), "create index i on t using text (s)"], ["insert into t (k, s) values (7000, 'v12 again')", 'delete from t where k = 12'], ["select k from t where matches(s, 'v12') order by k", "select k from t where s like 'v12%' order by k"]),
    'keys': (['create table t (id int primary key, a int check (a > 0), b varchar unique)', "insert into t values (1, 1, 'x'), (2, 2, 'y')"], ["insert into t values (3, 3, 'z')", 'delete from t where id = 1', "insert into t values (1, 9, 'x')"], ['select * from t order by id']),
    'generated': (['create table t (a int, b int generated always as (a * 2))', 'insert into t (a) values (1), (2)'], ['insert into t (a) values (3)', 'delete from t where a = 1'], ['select a from t order by a']),
    'collated': (["create table t (k int, s varchar collate nocase)", "insert into t values (1, 'A'), (2, 'a'), (3, 'B')"], ["insert into t values (4, 'b')", "delete from t where s = 'a' and k = 1"], ["select k from t where s = 'a' order by k", 'select min(k), count(*) from t group by s order by 1', 'describe t']),
    'intervals': (["create table t (k int, i interval, h hugeint, j json, u usmallint, e enum('b', 'a'), bi bit)", "insert into t values (1, interval 1 day, 99999999999999999999999999999999999999, '{\"a\": 1}', 65535, 'a', '101')"], ["insert into t values (2, interval 1 month, -1, '[1]', 0, 'b', '1')", 'delete from t where k = 1'],
                  ['select * from t order by k']),
}


def run(b, d, q):
    r = subprocess.run([b, '--folder', d, q], capture_output=True, text=True, timeout=120)
    if r.returncode: return next((l for l in r.stderr.split('\n') if l.strip()), 'no message')[:220]
    # Without the headings, which DESCRIBE shows for tables: what expressions are called may change between versions.
    return [tuple(l) for l in csv.reader(io.StringIO(r.stdout)) if l and not l[0].startswith('time_us')][1:]


bad = right = 0; lacks = []
for name, (make, change, see) in CASES.items():
    if ONLY and not any(o in name for o in ONLY): continue
    for one, two in ((OLD, NEW), (NEW, OLD)):
        d = tempfile.mkdtemp(prefix='versions-'); ok = True
        def step(b, qs):
            """Runs `qs` with `b`; says whether all worked."""
            global bad
            for q in qs:
                a = run(b, d, q)
                if isinstance(a, str):
                    if b == OLD: lacks.append(f'{name}: old {"made nothing of" if b == one else "refused, after new made it,"} {q[:90]}: {a}')
                    else: bad += 1; print(f'FAULT {name}, {NAME[one]} first: new says {a}\n    to {q[:160]}')
                    return False
            return True
        def look(when):
            global bad, right
            for q in see:
                a, b = run(OLD, d, q), run(NEW, d, q)
                if a == b and not isinstance(b, str): right += 1
                elif isinstance(a, str) and not isinstance(b, str): lacks.append(f'{name}: old reads nothing {when} by {NAME[one]}: {q[:80]}: {a}')
                elif isinstance(b, str) and a == b: lacks.append(f'{name}: both refuse {q[:80]}: {a}')
                else: bad += 1; x = [r for r in a if r not in b][:2]; y = [r for r in b if r not in a][:2] if not isinstance(b, str) else b; print(f'DIFFERENT {name} {when}, {NAME[one]} first: {q[:120]}\n    old {str(x)[:300]}\n    new {str(y)[:300]}')
        if step(one, make):
            look('made')
            if step(two, change): look('changed'); step(one, ['select 1']) and look('read again')
        shutil.rmtree(d)
for x in dict.fromkeys(lacks): print('LACKS', x)
print(f'{right} answers alike, {bad} faults, {len(set(lacks))} that a version lacks'); sys.exit(bad > 0)
