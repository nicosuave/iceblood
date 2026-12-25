"""Compares GROUP BY, DISTINCT, count(DISTINCT), max and min of struct columns with DuckDB, on random structs with nulls inside and out, read
from a file: python3 tests/nested/struct_keys.py BINARY SEED N"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
VALUES = {
    'int': ['1', '2', '-5'], 'bigint': ['1', '4294967296', '-9223372036854775808'], 'double': ['1.5', '0.0', "'nan'", "'-inf'"], 'float': ['1.5', '0.0', "'nan'"],
    'decimal(5,2)': ['1.25', '-3.5'], 'decimal(30,3)': ['12345678901234567890.125', '-3.5'], 'varchar': ["'a'", "''", "'é'", "'abcdefghi'"], 'date': ["'2020-01-01'", "'1960-05-05'"],
    'timestamp': ["'2020-01-01 10:00:00'", "'1960-05-05'"], 'boolean': ['true', 'false'], 'blob': ["'a'", "'bb'"], 'int[]': ['[1, 2]', '[]', '[null]'], 'struct(p int, q varchar)': ["{'p': 1, 'q': 'x'}", "{'p': null, 'q': 'y'}"],
}
con = duckdb.connect()
wrong = refused = 0
place = os.path.join(tempfile.mkdtemp(), 's.parquet')

def ours(q):
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if p.returncode: return None, p.stderr[:200]
    rows = [[None if x == 'NULL' else x for x in r or ['']] for r in csv.reader(io.StringIO(p.stdout))]
    return rows[1:], ''

def theirs(q):
    try: return [[None if x is None else str(x).replace('-nan', 'nan') for x in r] for r in con.execute(q).fetchall()], ''
    except duckdb.Error as e: return None, str(e)[:200]

def query():
    f = rnd.choice(names)
    where = rnd.choice(['', '', ' where k > 3', ' where s is not null', f' where s.{f} is not null', ' where k < 0'])
    t = f"'{place}'{where}"
    aggs = ', '.join(rnd.sample(['count(*)', 'sum(k)', 'max(g)', 'min(k)', f'count(s.{f})', f'count(distinct s.{f})', 'max(s)::varchar', '(min(s) filter (k > 5))::varchar', 'count(distinct s)'], rnd.randint(1, 3)))
    other = rnd.choice(['', '', 'g, ', f's.{f}::varchar, '])
    m = rnd.choice(['max', 'min'])
    if rnd.random() < .35:
        # Different structs, read or made, beside what else two groupings can take and not.
        e = rnd.choice(['s', 's', '(g, k % 3)', f'(s.{f}, g)', f"{{'a': s.{f}, 'b': 7, 'c': null}}", '(1, 2)', '(k, g, k > 9)', '(s, g)'])
        beside = ''.join(', ' + x for x in rnd.sample(['count(*)', 'sum(k)', 'count(g)', 'min(k)', 'max(g)', 'sum(k) filter (k > 5)', 'count(*) filter (g = 1)', f'count(distinct {e})', 'count(distinct g)', 'avg(k)', f'count(distinct {e}) filter (k > 5)'], rnd.choice([0, 0, 1, 2])))
        by = rnd.choice(['', '', 'g', f's.{f}', '(k % 2)', 's', 'rollup (g)'])
        q = f"select {by.replace('rollup (g)', 'g') + '::varchar, ' if by else ''}count(distinct {e}){beside} from {t}{' group by ' + by if by else ''}"
        return rnd.choice([q, q, q, q.replace(' from ', ' n from ', 1) + ' having count(*) > 2' if by else f'select * from ({q}) where 1 = 1', f'select count(distinct x) from (select unnest(l) x from {t})', f'select count(distinct x), count(*), sum(k) from (select {e} x, k from {t})'])
    return rnd.choice([
        f'select {other}s::varchar, {aggs} from {t} group by {other}s',
        f"select {other}x::varchar, {aggs} from (select *, {{'u': s.{f}, 'v': k % 2, 'w': 7}} x from {t}) group by {other}x",
        f'select s::varchar, s.{f}::varchar, count(*) from {t} group by s having count(*) > 1',
        f'select x.{f}::varchar, sum(n) from (select s x, count(*) n from {t} group by s) group by x.{f}',
        f'select count(*), count(x), sum(n) from (select s x, count(*) n from {t} group by s)',
        f'select s::varchar from (select distinct s from {t})',
        f'select g, s::varchar from (select distinct g, s from {t})',
        f'with a as (select s, count(*) n from {t} group by s) select x.s::varchar, x.n, y.n from a x join a y on x.s = y.s',
        f'select u::varchar, count(*) from (select unnest(l) u from {t}) group by u',
        f'select u::varchar, count(*) from (select k, unnest(l) u from {t}) group by u, k % 2',
        f'select {m}(s)::varchar from {t}', f'select {m}(s).{f}::varchar from {t}', f'select {m}(s)::varchar, count(*) from {t}', f'select {m}(u)::varchar from (select unnest(l) u from {t})',
        f'select g, {m}(s)::varchar from {t} group by g', f'select {m}(x)::varchar from (select s x from {t} group by s)',
        f'select k from {t} {"and" if where else "where"} s = (select {m}(s) from {t})',
        f'select s::varchar, count(*) from {t} group by rollup (s)',
    ])

for i in range(N):
    if i % 10 == 0:
        types = [rnd.choice(list(VALUES)[:11] if rnd.random() < .93 else list(VALUES)) for _ in range(rnd.choice([1, 2, 2, 3, 4, 9]))]
        names = [f'f{j}' for j in range(len(types))]
        typ = 'struct(' + ', '.join(f'{a} {b}' for a, b in zip(names, types)) + ')'
        def one():
            if rnd.random() < .15: return f'null::{typ}'
            return '{' + ', '.join(f"'{a}': {'null' if rnd.random() < .25 else '(' + rnd.choice(VALUES[b][:rnd.randint(1, 4)]) + ')'}::{b}" for a, b in zip(names, types)) + f'}}::{typ}'
        rows = [f"({k}, {rnd.choice(['1', '2', 'null'])}, {one()}, {'null' if rnd.random() < .1 else '[' + ', '.join(one() for _ in range(rnd.randint(0, 3))) + ']'}::{typ}[])" for k in range(rnd.randint(1, 40))]
        con.execute(f"copy (select k, g::int g, s::{typ} s, l from (values {', '.join(rows)}) t(k, g, s, l)) to '{place}' (format parquet, row_group_size {rnd.choice([5, 1000])})")
    q = query()
    (a, why), (b, no) = ours(q), theirs(q)
    if a is None and b is None:
        refused += 1
        if os.environ.get('SHOW'): print('REFUSED', q, why, no)
        continue
    if a is not None and b is not None: a, b = (sorted(x, key=str) for x in (a, b))
    if a != b:
        wrong += 1
        print('WRONG', typ, q, '\n  ours', str(a or why)[:500], '\n  duck', str(b or no)[:500])
print(f'seed {SEED}: {N} queries, {wrong} wrong, {refused} refused by both')
