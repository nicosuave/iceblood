"""Compares list functions that order, count apart or add up elements with DuckDB, on random lists of every type, both read
from a file and made in the query: python3 tests/nested/ordered.py BINARY SEED N"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
VALUES = {
    'int': ['1', '2', '3', '-5', '2147483647', '-2147483648', '7'],
    'bigint': ['1', '9223372036854775807', '-9223372036854775808', '4', '4294967296', '-4294967297'],
    'tinyint': ['1', '127', '-128', '3'],
    'double': ['1.5', '0.0', "'nan'", "'inf'", "'-inf'", '-2.25', '1e10'],
    'float': ['1.5', '0.0', "'nan'", "'inf'", '-2.25'],
    'decimal(5,2)': ['1.25', '-3.5', '999.99'],
    'decimal(30,3)': ['12345678901234567890.125', '-3.5', '999.99', '-12345678901234567890.125'],
    'varchar': ["'a'", "''", "'abcdefgh'", "'abcdefghi'", "'abcdefgha'", "'é'", "'B'", "'abcdefg'"],
    'date': ["'2020-01-01'", "'1960-05-05'", "'2020-01-02'"],
    'timestamp': ["'2020-01-01 10:00:00'", "'1960-05-05'"],
    'blob': ["'a'", "'bb'", "''"],
    'struct(a int, b varchar)': ["{'a': 1, 'b': 'x'}", "{'a': 1, 'b': null}", "{'a': null, 'b': 'y'}", "{'a': 2, 'b': ''}"],
}
CALLS = ['list_sort(l)', "list_sort(l, 'desc')", "list_sort(l, 'asc', 'nulls first')", 'list_reverse_sort(l)', "list_sort(l, 'desc', 'nulls last')", 'list_grade_up(l)',
    'list_distinct(l)', 'len(list_distinct(l))', 'list_unique(l)', 'list_sort(list_distinct(l))', 'list_sort(l)[1]', 'list_sort(l)[-1]', 'list_sort(l)[2:3]',
    'list_min(l)', 'list_max(l)', 'list_max(list_transform(l, lambda x: x))', 'list_min(list_filter(l, lambda x: x is not null))',
    'list_sort([x for x in l if x = l[1]])', 'list_contains(l, l[2])', 'list_position(l, l[2])', 'l[1] = l[2]', 'to_json(list_sort(l))']
SUMS = ['list_sum(l)', 'typeof(list_sum(l))', 'list_sum(list_sort(l)[1:2])', 'list_sum(list_filter(l, lambda x: x is not null))', "list_aggregate(l, 'sum')"]
# Whole queries, over rows with a list and a struct that has it.
WHOLE = ['select 0, max(l)::varchar from {t}', 'select 0, min(l)::varchar from {t}', 'select 0, max(s)::varchar from {t}', 'select 0, min(s)::varchar from {t}',
    'select k % 3, max(s)::varchar from {t} group by 1 order by 1', 'select k, s::varchar from {t} order by s, k', 'select k, unnest(list_sort(l))::varchar r from {t} order by k, r nulls first']

con = duckdb.connect()
wrong = refused = 0
place = os.path.join(tempfile.mkdtemp(), 'l.parquet')

def ours(q):
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if p.returncode: return None, p.stderr[:200]
    rows = [[None if x == 'NULL' else x for x in r] for r in csv.reader(io.StringIO(p.stdout)) if r and not r[0].startswith('time_us')]
    return rows[1:], ''

def theirs(q):
    try: return [[None if x is None else str(x).replace('-nan', 'nan') for x in r] for r in con.execute(q).fetchall()], ''
    except duckdb.Error as e: return None, str(e)[:200]

for i in range(N):
    t = rnd.choice(list(VALUES))
    rows = []
    for k in range(rnd.randint(1, 12)):
        xs = ['null' if rnd.random() < .15 else rnd.choice(VALUES[t]) for _ in range(rnd.choice([0, 1, 2, 5, 17, 40]))]
        rows.append(f"({k}, {'null' if rnd.random() < .1 else '[' + ', '.join(f'({x})::{t}' for x in xs) + ']'}::{t}[])")
    src = f"(select k, l, {{'l': l, 'k': k % 2}} s from (values {', '.join(rows)}) t(k, l))"
    if rnd.random() < .7:
        con.execute(f"copy {src} to '{place}' (format parquet)")
        src = f"'{place}'"
    if rnd.random() < .25: f, q = '', rnd.choice(WHOLE).format(t=src)
    else:
        f = rnd.choice(CALLS + (SUMS if t in ('int', 'bigint', 'tinyint', 'double', 'decimal(5,2)', 'decimal(30,3)') else []))
        q = f'select k, ({f})::varchar r from {src} order by k'
    (a, why), (b, no) = ours(q), theirs(q)
    if a is None and b is None:
        refused += 1
        continue
    # DuckDB gives distinct values in the order of its hash table.
    if f == 'list_distinct(l)' and a is not None and b is not None:
        a, b = ([[k, v and sorted(v[1:-1].split(', '))] for k, v in x] for x in (a, b))
    if a != b:
        wrong += 1
        print('WRONG', t, q[:600], '\n  ours', str(a or why)[:400], '\n  duck', str(b or no)[:400])
print(f'seed {SEED}: {N} queries, {wrong} wrong, {refused} refused by both')
