"""Differential test of scalar expression forms against DuckDB: PostgreSQL's catalog functions, OPERATOR(), functions with a schema,
arrays of arrays and casts between UUID and BLOB.

usage: expressions.py ICEBLOOD
Runs each expression alone and over a column. An error in DuckDB must be one in iceblood, except for LOOSER."""
import csv, io, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, D = sys.argv[1], tempfile.mkdtemp()
U = "00112233-4455-6677-8899-aabbccddeeff"
B = r"\x00\x11\x223DUfw\x88\x99\xAA\xBB\xCC\xDD\xEE\xFF"
ROLES = ['any_column', 'database', 'foreign_data_wrapper', 'function', 'language', 'schema', 'sequence', 'server', 'table', 'tablespace']
VISIBLE = ['collation', 'conversion', 'function', 'opclass', 'operator', 'opfamily', 'table', 'ts_config', 'ts_dict', 'ts_parser', 'ts_template', 'type']
FORMS = [f"has_{w}_privilege({a})" for w in ROLES for a in ("'x', 'select'", "'u', 'x', 'select'", "null, null")] + ["has_column_privilege('x', 'c', 'select')", "has_column_privilege('u', 'x', 'c', 'select')"]
FORMS += [f'pg_{w}_is_visible({{n}})' for w in VISIBLE] + [f'pg_catalog.format_type({o}, {m})' for o in (16, 17, 20, 21, 23, 700, 701, 1043, 1082, 1083, 1114, 1184, 1186, 1266, 1560, 1700, 2950, 1, 'null') for m in ('-1', 'null', '5', '10002')]
FORMS += ["pg_has_role('a', 'b')", "pg_has_role('a', 'b', 'c')", 'pg_is_other_temp_schema(1)', 'pg_my_temp_schema()', 'inet_client_addr()', 'inet_client_port()', 'inet_server_addr()', 'inet_server_port()',
          "obj_description({n}, 'pg_class')", "shobj_description({n}, 'pg_class')", 'col_description({n}, 1)', 'pg_conf_load_time() is not null', 'pg_postmaster_start_time() <= now()', "pg_get_expr('a + 1', {n})",
          'pg_size_pretty({n})', 'pg_size_pretty(123456789)', 'pg_size_pretty(null)', 'pg_size_pretty(-{n} * 5000)', 'current_schemas(true)', 'current_schemas(false)', 'current_schemas(null)', 'current_schemas({n} > 1)',
          'main.abs(-{n})', 'pg_catalog.abs(-{n})', 'system.main.abs(-{n})', "system.pg_catalog.pg_table_is_visible({n})", 'main.count(*)', 'main.sum({n}) + 1', 'foo.abs(1)', '{n}.abs()', 'sum_no_overflow({n})', 'typeof(sum_no_overflow({n}))',
          'sum_no_overflow({n} + 0.5)']
SYMBOLS = ['+', '-', '*', '/', '//', '%', '**', '^', '=', '!=', '<', '<=', '>', '>=', '&', '|', '<<', '>>', '<>', '==']
FORMS += [f'{{n}} operator({s}{o}) 2' for o in SYMBOLS for s in ('', 'main.', 'system.main.', 'pg_catalog.')] + [f'9 - {{n}} operator({o}) 3 {p} 1 operator({q}) 2' for o in '+*-%' for p in '+*-' for q in '+*-/']
FORMS += ["'a' operator(||) 'b'", "'ab' operator(~~) 'a%'", "'ab' operator(!~~) 'a%'", "'AB' operator(~~*) 'a%'", "'AB' operator(!~~*) 'a%'", "'ab' operator(~) 'b'", "'ab' operator(pg_catalog.~) '^(ab)$' collate pg_catalog.default", "'ab' operator(!~) 'b'",
          '[1, 2] operator(@>) [1]', '[1] operator(<@) [1, 2]', '[1] operator(&&) [1, 2]', "'abc' operator(^@) 'ab'", "'{\"a\": 1}'::json operator(->>) 'a'", '1 operator(and) 2', '1 operator() 2', '{n} operator(<) 2 = true']
NESTED = ['[[1, 2, 3], [4, 5, 6]]', '[[1, {n}], [3, 4]]', '[[{n}, 2], null]', '[null, [1, 2]]', 'null', '[[1, null]]', '[]', "'[[1, 2], [3, 4]]'", '[[1], [2, 3]]']
FORMS += [f'({v})::{t}{s}' for v in NESTED for t in ('int', 'varchar', 'double') for s in ('[3][2]', '[2][2]', '[2][]', '[][2]', '[][]', '[2]', '[2][1]')] + [f'try_cast({v} as int{s})' for v in NESTED for s in ('[3][2]', '[2][2]', '[2][]', '[][2]')]
FORMS += [f'[[[1, 2], [{{n}}, 4]], [[5, 6], [7, 8]], [[5, 6], [7, 8]]]::int{s}' for s in ('[2][2][3]', '[2][2][]', '[2][][3]', '[][2][3]', '[2][3][2]', '[3][2][3]', '[][][3]', '[][3][]')] + ['([1, 2, 3]::int[3])[2]', '(([[1, 2], [3, 4]]::int[2][2])[2])[1]']
FORMS += [f"uuid '{U}'::blob", f"'{B}'::blob::uuid", "'abc'::blob::uuid", "try_cast('abc'::blob as uuid)", f"('{U[:-1]}' || {{n}})::uuid::blob", f"('{U[:-1]}' || {{n}})::uuid::blob::uuid", f"[uuid '{U}']::blob[]", f"['{B}'::blob]::uuid[]",
          f"{{'a': uuid '{U}'}}::struct(a blob)", "('ab' || {n})::blob::uuid", "try_cast(('ab' || {n})::blob as uuid)", 'null::uuid::blob', 'null::blob::uuid']
FORMS += ["generate_series(date '2024-01-01', date '2024-03-01', '1 month')", "range(timestamp '2024-01-01', timestamp '2024-01-03', '1 day')", "generate_series(1, 5, '2')", "generate_series(date '2024-01-01', date '2024-01-03', 'x')", "range(1, 5, 'x')"]
# DuckDB has no function for these operators of PostgreSQL, or none that OPERATOR() finds.
LOOSER = ('current_schemas(n', 'pg_catalog.abs', 'operator(<>', 'operator(==', 'operator(~)', 'operator(!~)', 'operator(pg_catalog.', 'operator(main.', 'operator(system.', 'operator(->', 'operator(=')

def run(q):
    c = duckdb.connect(config={'threads': 1})
    try: want = [str(r[0]) for r in c.execute(q).fetchall()]
    except duckdb.Error as e: want = None
    p = subprocess.run([BIN, q], capture_output=True, text=True, cwd=D)
    got = [r[0] if r else '' for r in csv.reader(io.StringIO(p.stdout))][1:] if p.returncode == 0 else None
    if want is not None: want = ['NULL' if w == 'None' else w for w in want]
    if got == want or want == [''] and got == []: return True
    if want is None and any(w in q for w in LOOSER): return True
    print(q, '\n  duckdb  ', want, '\n  iceblood', got if got is not None else p.stderr.strip()[:200])
    return False

queries = []
for f in FORMS:
    queries.append(f"select ({f.replace('{n}', '1')})::varchar as r")
    if '{n}' in f: queries.append(f"select ({f.replace('{n}', 'n')})::varchar as r from (select n::integer as n from range(1, 4) t(n)) order by 1")
with ThreadPoolExecutor(4) as pool: bad = list(pool.map(run, queries)).count(False)
print('expressions', len(queries), 'bad', bad)
sys.exit(bad > 0)
