"""Random filters with `<>` on whole numbers, dates and decimals against DuckDB: a value that most rows have, one that a row group
has alone or not at all, columns with and without a dictionary, nulls, several of them on one column, beside ranges, sets and the
keys of a join, and in a table joined to a grouping of itself: python3 tests/sql-compare/left_out.py BIN SEED N"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
place = os.path.join(tempfile.mkdtemp(), 't.parquet')
con = duckdb.connect()
con.execute(f"select setseed({(SEED % 100) / 100})")
con.execute(f"""copy (select i, case when random() < .97 then 0 else (random() * 20)::int end a, case when random() < .1 then null else i // 9000 end b,
  (random() * 1000)::int c, case when random() < .5 then null when random() < .5 then 7 else (random() * 1e12)::bigint end d,
  date '2024-01-01' + (i // 4000)::int e, ((random() * 4)::int - 2)::decimal(38, 0) * case when random() < .3 then 10000000000000000000 else 1 end f, (random() * 3)::int::smallint g,
  case when i < 30000 then 5 when random() < .5 then 5 end h
  from range(90000) t(i)) to '{place}' (format parquet, compression {rnd.choice(['snappy', 'zstd'])}, dictionary_size_limit {rnd.choice([1, 500, 100000])}, row_group_size {rnd.choice([9000, 30000, 90000])})""")
VALUES = {'a': [0, 0, 0, 3, 99], 'b': [0, 1, 4, 9, -1], 'c': [0, 500], 'd': [7, 0], 'e': ["date '2024-01-03'", "date '2024-01-01'", "date '2023-01-01'"], 'f': [0, 1, -2, 10000000000000000000], 'g': [0, 1], 'h': [5, 6]}

def cond(t=''):
    x = rnd.choice('aabcdefgh')
    v = lambda: rnd.choice(VALUES[x])
    return rnd.choice([f'{t}{x} <> {v()}'] * 6 + [f'{v()} <> {t}{x}', f'{t}{x} >= {v()}', f'{t}{x} not in ({v()}, {v()})', f'{t}{x} in ({v()}, {v()}, {v()})', f'{t}{x} is not null', f'{t}i > {rnd.randrange(90000)}', f'{t}c < {rnd.randrange(1000)}'])

def conds(t=''): return ' and '.join(cond(t) for _ in range(rnd.randint(1, 4)))

def query():
    x, y = rnd.choice('abcdefgh'), rnd.choice('abcdfgh')
    return rnd.choice([
        f'select count(*) from T where {conds()}',
        f'select count(*), sum({y}), min({x}), max({x}) from T where {conds()}',
        f'select {x}, count(*) n from T where {conds()} group by {x} order by n desc, {x} nulls last limit 8',
        f'select i, {x}, {y} from T where {conds()} order by i limit 12',
        f"select count(*), sum(t.i) from T t join (select distinct c from T where i < {rnd.choice([50, 900])}) u on t.c = u.c where {conds('t.')}",
        f"select count(*), sum(t.i) from T t where t.c < 40 and {conds('t.')} and t.i > (select avg(u.i) from T u where u.c = t.c and {conds('u.')})",
        f'select (select count(*) from T where {conds()}), (select sum(i) from T where {conds()})',
    ]).replace('T', f"'{place}'")

def same(a, b):
    try: return a == b or abs(float(a) - float(b)) <= 1e-9 * abs(float(b))
    except ValueError: return False

wrong = 0
for _ in range(N):
    q = query()
    want = [['' if v is None else str(v) for v in r] for r in con.execute(q).fetchall()]
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    got = [['' if v == 'NULL' else v for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    if p.returncode or len(got) != len(want) or not all(len(r) == len(s) and all(map(same, r, s)) for r, s in zip(got, want)):
        wrong += 1
        print('WRONG', q, '\n  ours', str(got)[:300], p.stderr[:200] if p.returncode else '', '\n  duck', str(want)[:300])
print(f'seed {SEED}: {N} queries, {wrong} wrong')
sys.exit(wrong > 0)
