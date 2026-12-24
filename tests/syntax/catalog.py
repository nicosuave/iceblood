"""Differential test of catalog introspection against DuckDB: information_schema, duckdb_*(), and PRAGMA table_info.

usage: catalog.py ICEBLOOD [-v]
Runs the same DDL in both and compares every column that both return, except object ids and values that name the engine or
its catalog. `-v` lists the columns of DuckDB that iceblood lacks."""
import csv, io, subprocess, sys, tempfile
import duckdb

BIN, D = sys.argv[1], tempfile.mkdtemp()
C = duckdb.connect()
DDL = ['create schema a', 'create schema b',
       "create table a.t(i integer not null, b bigint, d decimal(5, 2), e decimal(38, 0), f float, g double, s varchar, o boolean, dt date, ts timestamp, tz timestamptz, l integer[], st struct(x integer, y varchar), \"T u\" integer)",
       "insert into a.t(i, s) values (1, 'x'), (2, 'y')", 'create table a.empty(k bigint)', 'create table b.t as select 1 as only_b', 'create view b.v as select i, s from a.t']
SESSION = 'create temp table own as select 1 as x; create temp view ownv as select 2::bigint as y'
# Oids, engine names, and what Iceberg has no notion of or iceblood computes differently.
IGNORED = {'table_catalog', 'catalog_name', 'schema_owner', 'database_name', 'type', 'sql', 'data_type_id', 'estimated_size'}
QUERIES = ["from information_schema.tables where table_schema in ('a', 'b', 'main')", "from information_schema.columns where table_schema in ('a', 'b', 'main')", "from information_schema.schemata where schema_name in ('a', 'b')",
           "from duckdb_tables()", "from duckdb_columns() where not internal", "from duckdb_views() where not internal", "from duckdb_schemas() where schema_name in ('a', 'b')", "from pragma_table_info('a.t')", "from pragma_table_info('own')", "from pragma_show('a.t')",
           "select table_schema, count(*) as n from information_schema.columns where data_type = 'INTEGER' and table_schema in ('a', 'b', 'main') group by table_schema",
           "select t.table_name, c.column_name from information_schema.tables t join information_schema.columns c using (table_schema, table_name) where t.table_type = 'VIEW' and table_schema in ('b', 'main')",
           "from duckdb_keywords()", "from duckdb_constraints() where schema_name in ('a', 'b')", "from duckdb_indexes()", "from duckdb_temporary_files()", "from duckdb_variables()", "from duckdb_sequences()",
           "select distinct lower(type_name) as type_name, logical_type, type_category from duckdb_types() where logical_type not in ('BIGNUM', 'TYPE') and lower(type_name) not like '%time zone' and type_name not ilike 'parquet_variant'",
           "select * replace (len(examples) as examples, parameters::varchar as parameters, parameter_types::varchar as parameter_types) from duckdb_functions() where function_type not like '%macro' and coalesce(return_type, '') <> 'BIGNUM' and not list_contains(parameter_types, 'BIGNUM') and function_name in ('strftime', 'sum', 'range', 'list_transform', 'date_trunc', 'concat_ws', 'row_number', 'histogram', 'json_extract', 'list_sum', 'regexp_replace', 'age', 'now', 'random', '+', '||', 'st_astext', 'generate_series', 'read_csv')",
           "select function_name, function_type, count(*) as n from duckdb_functions() where function_name in (select function_name from duckdb_functions() where contains(description, 'list')) and function_name not like '%sort_key' and function_name not in ('remap_struct', 'current_schemas', 'to_aggregate_state') group by all",
           "create macro m1(a, b := 10) as a * b + 1; create macro tm(x) as table select x as y; select function_name, function_type, parameters, parameter_types, internal from duckdb_functions() where not internal and function_name not like '%own%'",
           "select extension_name, loaded, installed from duckdb_extensions() where extension_name in ('json', 'parquet', 'core_functions')", "pragma table_info('b.v')", "pragma table_info(a.t)"]
REFUSED = ["from pragma_table_info('a.nothing')", 'from pragma_table_info()', 'from duckdb_tables(1)', 'from information_schema.nothing', 'pragma table_info']

def run(q):
    p = subprocess.run([BIN, '--folder', D, q], capture_output=True, text=True, encoding='utf-8')
    return p.returncode, p.stdout, p.stderr.strip()

for q in DDL:
    C.execute(q)
    code, _, err = run(q)
    if code: sys.exit(f'{q}\n{err}')
for q in SESSION.split(';'): C.execute(q)

def text(v): return 'NULL' if v is None else '[' + ', '.join(map(text, v)) + ']' if isinstance(v, list) else str(v).lower() if isinstance(v, bool) else str(v)

bad = 0
for q in QUERIES:
    r = C.execute(q)
    names = [d[0] for d in r.description]
    want = [dict(zip(names, map(text, row))) for row in r.fetchall()]
    code, out, err = run(f"{SESSION}; select 'next' as mark; {q}")
    rows = list(csv.reader(io.StringIO(out)))
    if code or ['next'] not in rows:
        bad += 1
        print('FAILED', q, err[:300])
        continue
    rows = rows[rows.index(['next']) + 1:]
    got = [dict(zip(rows[0], row)) for row in rows[1:]]
    both = [n for n in names if n in rows[0] and n not in IGNORED and not n.endswith('oid')]
    key = lambda rs: sorted(tuple(x[n] for n in both) for x in rs)
    if key(want) != key(got):
        bad += 1
        print('DIFFERENT', q, '\n  columns', both)
        for x in sorted(set(key(want)) ^ set(key(got)))[:8]: print('   duckdb' if x in key(want) else '   ours  ', x)
    extra = [n for n in rows[0] if n not in names]
    if extra: bad += 1; print('NOT IN DUCKDB', q, extra)
    lacking = [n for n in names if n not in rows[0]]
    if lacking and '-v' in sys.argv: print(q, 'lacks', lacking)
for q in REFUSED:
    code, _, err = run(q)
    if code == 0 or 'trap' in err: bad += 1; print('SHOULD FAIL', q, err[:200])
    elif '-v' in sys.argv: print(q, '=>', err.split('\n')[0])
print(f'catalog {len(QUERIES) + len(REFUSED)} bad {bad}')
sys.exit(bad > 0)
