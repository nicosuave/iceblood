"""Differential test of implicit and explicit casts against DuckDB.

usage: coerce.py ICEBLOOD [-v]
Combines every pair of types in CASE, COALESCE, UNION ALL, list literals, VALUES, comparisons, IN, joins and casts, each also on
a VARCHAR column. Fails on what DuckDB answers and iceblood refuses or answers differently, except KNOWN. What only iceblood
accepts is counted, and printed with -v."""
import csv, io, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, D = sys.argv[1], tempfile.mkdtemp()
VALUES = {'BOOLEAN': 'true', 'INTEGER': '1::integer', 'DOUBLE': '1.5::double', 'VARCHAR': "(select 'true' limit 1)", 'DATE': "date '2020-01-02'",
          'TIMESTAMP': "timestamp '2020-01-02 03:04:05'", 'TIME': "time '01:02:03'", 'INTERVAL': 'interval 1 day', 'BLOB': "'ab'::blob", 'JSON': "'1'::json",
          'DECIMAL(5,2)': '1.5::decimal(5,2)', 'TIMESTAMPTZ': "timestamptz '2020-01-02 03:04:05+00'", 'UUID': "'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid"}
TEXTS = {'INTEGER': '1', 'DOUBLE': '1.5', 'DATE': '2020-01-02', 'TIMESTAMP': '2020-01-02 03:04:05', 'TIMESTAMPTZ': '2020-01-02 03:04:05+00', 'TIME': '01:02:03', 'INTERVAL': '1 day',
         'DECIMAL(5,2)': '1.5', 'UUID': 'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11', 'BOOLEAN': 'true', 'JSON': '1', 'BLOB': 'ab', 'HUGEINT': '12', "ENUM('a','b')": 'a', 'INTEGER[]': '[1]',
         'TINYINT': '7', 'UBIGINT': '7', 'BIT': '101'}
PAIRS = ['select case when 1 = 1 then {x} else {y} end as r', 'select coalesce({x}, {y}) as r', 'select {x} as r union all select {y}', 'select [{x}, {y}] as r', 'from (values ({x}), ({y})) v(r)',
         'select {x} = {y} as r', 'select {x} in ({y}) as r', 'select greatest({x}, {y}) as r']
ALONE = ['select {x} and true as r', 'select not {x} as r', 'select 1 as r where {x}', 'select case when {x} then 1 end as r', 'select if({x}, 1, 2) as r']
CASTS = ['select {x}::{t} as r', 'select [{x}]::{t}[] as r', "select {{'a': {x}}}::struct(a {t}) as r", "select {{'a': {x}}}::map(varchar, {t}) as r", 'select map{{1: {x}}}::map(varchar, {t}) as r']
COLUMN = ['s = x', 'x = s', 'x < s', 's in (x)', 'x in (s)', 'x between s and s', 'coalesce(s, x)', 'case when true then x else s end', 'case when true then s else x end', '[s, x]', 'greatest(s, x)',
          's || x', 'nullif(x, s)', 'nullif(s, x)', 's is distinct from x', '(s, 1) = (x, 1)', 'if(true, x, s)', 's like x', 's + x', '- s', 'abs(s)', 'upper(x)', 'max(s) + 1', 'concat(s, x)',
          'x % 2', 'year(s)', 'round(s)', "replace(x, '1', '2')", 'left(x, 1)', 'case x when s then 1 end']
# JSON compares as text here; a UUID has no BLOB form; DuckDB compares a DECIMAL in a row by its digits as text.
KNOWN = {"select true = '1'::json as r", "select true in ('1'::json) as r", "select '1'::json = true as r", "select '1'::json in (true) as r",
         *(q.format(x=VALUES['UUID'], t='BLOB') for q in CASTS), f"select {VALUES['UUID']} = 'ab'::blob as r", f"select {VALUES['UUID']} in ('ab'::blob) as r",
         f"select 'ab'::blob = {VALUES['UUID']} as r", f"select 'ab'::blob in ({VALUES['UUID']}) as r"}

queries = []
for a, x in VALUES.items():
    queries += [q.format(x=x, y=y) for b, y in VALUES.items() if a != b for q in PAIRS] + [q.format(x=x) for q in ALONE]
    queries += [q.format(x=x, t=t) for t in [*VALUES, 'BIGINT'] for q in CASTS]
for t, v in TEXTS.items():
    rows = f"from (select s, '{v}'::{t} as x from (values ('{v}')) q(s) limit 1)"
    queries += [f'select {e} as r {rows}' for e in COLUMN if not (t.startswith('DECIMAL') and e.startswith('(s'))]
    queries += [f'select 1 as r {rows} where s = x', f"select count(*) as r {rows} a join (select '{v}'::{t} as y limit 1) b on a.s = b.y"]

def compare(q):
    c = duckdb.connect(config={'threads': 1})
    c.execute("set timezone = 'UTC'")
    q2 = f'select columns(*)::varchar from ({q})'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in c.execute(q2).fetchall())
    except Exception: want = None
    p = subprocess.run([BIN, '--folder', D, q2], capture_output=True, text=True, encoding='utf-8')
    got = sorted(csv.reader(io.StringIO(p.stdout.split('\n', 1)[1]))) if p.returncode == 0 else None
    return q, want, got, p.stderr.strip().split('\n')[0]

bad = only = 0
with ThreadPoolExecutor(4) as pool:
    for q, want, got, err in pool.map(compare, queries):
        if want is None:
            only += got is not None
            if got is not None and '-v' in sys.argv: print('only iceblood', q, got)
        elif want != got and q not in KNOWN:
            bad += 1
            print('DIFFERENT', q, '\n   duckdb  ', want, '\n   iceblood', got or err)
print(f'coerce {len(queries)} bad {bad}, only iceblood takes {only}')
sys.exit(bad > 0)
