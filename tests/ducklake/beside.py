"""Changes a DuckLake catalog in PostgreSQL while a transaction of DuckDB is open. DuckDB decides by changes_made whether it may still commit.

    python3 tests/ducklake/beside.py ICEBLOOD --postgres 'host=.. port=.. user=.. dbname=..'

Each case has a catalog of its own. DuckDB begins and makes one change, iceblood makes another that it conflicts with, and DuckDB's COMMIT has to
be refused. Then both read the same, no name is there twice, and DuckDB can open the catalog.
"""
import csv, io, os, shutil, subprocess, sys, tempfile
import duckdb

BIN, SERVER = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index('--postgres') + 1]
T = tempfile.mkdtemp(prefix='iceblood-lake-beside-')

# What is there, what DuckDB's transaction does, what iceblood does meanwhile, and a query of what is left.
ROWS = 'create table t (a int, v int); insert into t values (1, 10), (2, 20), (3, 30)'
FLUSH = "call ducklake_flush_inlined_data('lake')"
NESTED = 'create schema a; create schema a.b'
CASES = [
    (ROWS, FLUSH, 'delete from t where a = 1', 'from lake.main.t'),
    (ROWS, FLUSH, 'update t set v = v + 1 where a = 1', 'from lake.main.t'),
    (ROWS, FLUSH, 'truncate t', 'from lake.main.t'),
    (ROWS, FLUSH, 'insert overwrite t values (4, 40)', 'from lake.main.t'),
    (ROWS, 'delete from t where a = 1', 'delete from t where a = 1', 'from lake.main.t'),
    (NESTED, 'create table a.b.t (x int)', 'create table lake.a.b.t (y int)', 'from lake.a.b.t'),
    (NESTED, 'create view a.b.t as select 1 as x', 'create view lake.a.b.t as select 2 as y', 'from lake.a.b.t'),
    (NESTED, 'create schema a.c', 'create schema lake.a.c', None),
    (NESTED, 'drop schema a cascade', 'create table lake.a.b.t (y int)', 'from lake.a.b.t'),
    ('create table t (x int)', 'create table u (y int)', 'alter table t rename to u', 'from lake.main.u'),
    ('create view t as select 1 as x', 'create view u as select 2 as y', 'alter view t rename to u', 'from lake.main.u'),
    ('create view t as select 1 as x', 'alter view t rename to u', 'create or replace view t as select 3 as z', 'from lake.main.t'),
    (f'{NESTED}; create table a.t (x int)', 'insert into a.t select range from range(1000)', 'drop schema a cascade', None),
    (f'{NESTED}; create table a.b.t (x int)', 'insert into a.b.t select range from range(1000)', 'drop schema a cascade', None),
    ('create schema s; create macro s.plus(a) as a + 1; create macro s.one() as table select 1 as x', 'create table s.t (x int)', 'drop schema s cascade', None),
]


def server(q):
    c = duckdb.connect(); c.execute(f"load postgres; attach '{SERVER}' as s (type postgres)")
    try: return c.execute("select * from postgres_query('s', ?)", [q]).fetchall() if q.startswith('select') else c.execute("call postgres_execute('s', ?)", [q])
    finally: c.close()


bad = 0
for k, (first, theirs, ours, query) in enumerate(CASES):
    space = f'lake_beside_{os.getpid()}_{k}'; server(f'create schema {space}')
    opt = f"data_path '{T}/{k}/', meta_schema '{space}'"

    def duck():
        c = duckdb.connect(); c.execute(f"load ducklake; attach 'ducklake:postgres:{SERVER}' as lake ({opt}); use lake"); return c

    def ice(q):
        p = subprocess.run([BIN, '--no-init', '--mode', 'csv', f"attach 'ducklake:postgres:{SERVER}' as lake ({opt}); use lake; {q}"], capture_output=True, text=True, timeout=120)
        return [r for r in csv.reader(io.StringIO(p.stdout))] if p.returncode == 0 else p.stderr.strip()[:300]

    problems = []
    duck().execute(first)
    w = duck(); w.execute('begin'); w.execute(theirs)
    done = ice(ours)
    if isinstance(done, str): problems.append(f'iceblood: {done}')
    try: w.execute('commit'); problems.append("DuckDB's COMMIT was accepted")
    except duckdb.Error as e:
        if 'conflict' not in str(e): problems.append(f'COMMIT: {str(e)[:200]}')
    try:
        reader = duck(); reader.execute('from duckdb_tables()')
        if query:
            a, b = sorted([str(x) for x in r] for r in reader.execute(query).fetchall()), ice(query)
            if a != sorted(b[1:] if isinstance(b, list) else [[b]]): problems.append(f'DuckDB reads {a}, iceblood {b}')
    except duckdb.Error as e: problems.append(f'DuckDB afterwards: {str(e)[:200]}')
    live = server(f"select schema_id, lower(table_name) from {space}.ducklake_table where end_snapshot is null union all select schema_id, lower(view_name) from {space}.ducklake_view where end_snapshot is null")
    schemas = server(f'select parent_schema_id, lower(schema_name) from {space}.ducklake_schema where end_snapshot is null')
    if len(set(live)) < len(live) or len(set(schemas)) < len(schemas): problems.append(f'names that are there twice: {live} {schemas}')
    ids = {r[0] for r in server(f'select schema_id from {space}.ducklake_schema where end_snapshot is null')}
    if any(s not in ids for s, _ in live): problems.append(f'live without a schema: {live}')
    for p in problems: print(f'BAD {theirs} | {ours}: {p}')
    bad += bool(problems)
    server(f'drop schema {space} cascade')
shutil.rmtree(T)
print(f'{len(CASES)} cases, {bad} wrong')
sys.exit(bool(bad))
