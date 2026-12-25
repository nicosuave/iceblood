"""Random groupings under filters that nearly all rows pass, against DuckDB: the rows left out hold keys that no other row has, numbers that
overflow or divide by zero, and nulls: python3 tests/sql-compare/nearly_whole.py BIN SEED N"""
import csv, io, math, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
place = os.path.join(tempfile.mkdtemp(), 't.parquet')
con = duckdb.connect()
con.execute('set threads = 2')
con.execute(f"select setseed({(SEED % 100) / 100})")
# `p` is below 1000, and rows with a great one are the odd ones out.
con.execute(f"""copy (select i, p, case when p < 950 then (i * 7 % 3)::int else 1000 + p end a, case when p < 950 then ['x', 'y', 'zz'][1 + i % 3] else 'odd' || p end t,
  case when i % 5 = 0 then null else i % 4 end b, i // 700 c, (i % 90)::bigint * case when p < 950 then 1 else 100000000000000000 end big,
  case when p < 950 then 1 + i % 9 else 0 end z, (i % 1000)::decimal(12, 2) / 100 m, case when random() < .1 then null else (random() * 100)::int end n, (i % 64)::double / 4 x,
  date '2024-01-01' + (i % 40)::int d
  from (select i, (random() * 999)::int p from range(60000) t(i))) to '{place}' (format parquet, row_group_size {rnd.choice([7000, 30000, 60000])}, dictionary_size_limit {rnd.choice([1, 100000])})""")


def query():
    keys = rnd.choice([['a'], ['t'], ['a', 't'], ['b'], ['a', 'b'], ['c'], ['i % 2'], ['c', 'a'], ['p % 7'], ['d'], ['i']])
    some = ['count(*)', 'count(n)', 'sum(n)', 'min(p)', 'max(p)', 'sum(m)', 'sum(m * (1 - m))', 'avg(m)', 'min(x)', 'max(x)', 'sum(x)', 'sum(big * 100)', 'sum(big * big)', 'sum(100 // z)', 'min(n)', 'max(i)',
            'sum(case when n > 50 then 1 else 0 end)', 'count(*) filter (where n > 50)', 'sum(i) filter (where b = 1)', 'min(d)', 'sum(p * n)']
    aggs = rnd.sample(some, rnd.randint(1, 5))
    most = rnd.choice([949, 949, 940, 900, 880, 850, 990])
    # The odd rows only fail where they are kept.
    if most > 949: aggs = [a for a in aggs if 'big' not in a and 'z' not in a] or ['count(*)']
    where = [f'p <= {most}'] + rnd.choice([[], [], ['p >= 20'], ['i > 30'], ['(b is null or b < 3 or p > 100)']])
    if rnd.random() < .1: where = ['n is not null'] + (['p < 950'] if any('big' in a or 'z' in a for a in aggs) else [])
    having = rnd.choice(['', '', '', ' having count(*) > 20'])
    ks = ', '.join(keys)
    return f"select {ks}, {', '.join(aggs)} from '{place}' where {' and '.join(where)} group by {ks}{having}"


def cell(v): return '' if v is None or v == 'NULL' else str(v)


def same(a, b):
    if a == b: return True
    try: return '.' in a + b and math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
    except ValueError: return False


bad = 0
for k in range(N):
    q = query()
    want = sorted([cell(v) for v in r] for r in con.execute(q).fetchall())
    p = subprocess.run([BIN, '--no-init', *rnd.choice([[], ['--workers', '1']]), q], capture_output=True, text=True)
    got = sorted([cell(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode != 0 or len(got) != len(want) or not all(all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1
        print('BAD', q, p.stderr[-300:] if p.returncode else [(g, w) for g, w in zip(got, want) if not all(map(same, g, w))][:3], len(got), len(want))
print(f'seed {SEED}: {N} queries, {bad} wrong')
sys.exit(bad > 0)
